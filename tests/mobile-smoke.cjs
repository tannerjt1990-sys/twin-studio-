const {chromium, webkit} = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const [engine, voice, beat, captureMode] = process.argv.slice(2)
if (!['chromium','webkit'].includes(engine) || !voice || !beat) {
  throw new Error('Usage: node tests/mobile-smoke.cjs chromium|webkit VOICE.wav BEAT.wav [mic|upload|upload-layers]')
}
const root = process.env.TWNN_TEST_URL || 'http://localhost:3000'
const output = fs.mkdtempSync(path.join(os.tmpdir(), 'twnn-smoke-'))
async function run(type, settings, record) {
  const browser = await type.launch(settings)
  try {
    const ctx = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,acceptDownloads:true})
    await ctx.addInitScript(() => {
      const Audio = window.AudioContext || window.webkitAudioContext
      const create = Audio.prototype.createBufferSource
      window.mixSources = []
      Audio.prototype.createBufferSource = function () {
        const source = create.call(this)
        const { connect, start, stop } = source
        let gain
        let entry
        source.connect = function (node) {
          gain = node.gain
          return connect.call(this, node)
        }
        source.start = function (when, offset) {
          entry = {when, offset, gain:gain.value, get liveGain() { return gain.value }, stopped:false}
          window.mixSources.push(entry)
          return start.call(this, when, offset)
        }
        source.stop = function (...args) {
          entry.stopped = true
          return stop.apply(this, args)
        }
        return source
      }
    })
    const page = await ctx.newPage()
    const errors=[]; page.on('pageerror',e=>errors.push(e.message))
    await page.goto(root)
    await page.getByRole('button',{name:'Add vocal track'}).waitFor()
    assert.equal(await page.locator('.track-select').count(),1)
    assert.match(await page.locator('.track-select').first().innerText(),/Instrumental/)
    const overflow = await page.evaluate(()=>document.documentElement.scrollWidth > window.innerWidth)
    assert.equal(overflow,false)
    await page.locator('input[type=file]').nth(1).setInputFiles(beat)
    await page.getByRole('button',{name:'Select Instrumental clip',exact:true}).waitFor()
    await page.getByRole('button',{name:'Add track',exact:true}).click()
    const options = page.getByRole('dialog',{name:'Add track'})
    assert.deepEqual(await options.locator('li button').allTextContents(),['Verse 1','Verse 2','Verse 3','Hook','Ad-libs'])
    await options.getByRole('button',{name:'Verse 1',exact:true}).click()
    await page.getByRole('button',{name:'Record',exact:true}).waitFor()
    const scrubber = page.getByRole('slider',{name:'Playhead position'})
    await scrubber.focus()
    await page.keyboard.press('End')
    await page.keyboard.press('Home')
    assert.equal(Number(await scrubber.inputValue()),0)
    await page.keyboard.press('ArrowRight')
    assert.ok(Number(await scrubber.inputValue()) > 0)
    const loadProject = async () => (await (await ctx.request.get(root+'/api/projects')).json()).projects[0]
    const upload = async () => {
      const chooser = page.waitForEvent('filechooser')
      await page.getByRole('button',{name:'Upload',exact:true}).click()
      await (await chooser).setFiles(voice)
    }
    if (record) {
      const capture = async (first) => {
        await scrubber.focus()
        await page.keyboard.press('Home')
        for (let i=0;i<20;i++) await page.keyboard.press('ArrowRight')
        const previouslyStarted = await page.evaluate(()=>window.mixSources.length)
        await page.getByRole('button',{name:'Record',exact:true}).click()
        if (first) {
          const notice = page.getByRole('dialog',{name:'Headphones'})
          await notice.getByText("Use wired headphones so the beat doesn't record into your vocal.").waitFor()
          await notice.getByRole('checkbox').check()
          await notice.getByRole('button',{name:'Continue recording'}).click()
        }
        await page.getByRole('button',{name:'Stop recording'}).waitFor()
        await page.waitForFunction(count=>window.mixSources.length===count+1 && !window.mixSources.at(-1).stopped,previouslyStarted)
        await page.waitForTimeout(850)
        const saved = page.waitForResponse(response => response.url().includes('/source/vocal-') && response.request().method()==='POST')
        await page.getByRole('button',{name:'Stop recording'}).click()
        const response = await saved
        assert.equal(response.status(),200)
        const result = await response.json()
        return result.sources[result.lanes[0].id].offset || 0
      }
      const before = await capture(true)
      await page.getByRole('button',{name:'Recording settings'}).click()
      await page.getByLabel('Latency (ms)').fill('240')
      await page.getByRole('button',{name:'Save settings'}).click()
      const adjusted = await capture(false)
      assert.ok(Math.abs(adjusted-before-.24)<.09, `Saved offset changed by ${adjusted-before}s`)
      assert.equal(await page.evaluate(()=>localStorage.getItem('twnn-recording-latency-ms')),'240')
    } else await upload()
    await page.getByRole('button',{name:'Select Verse 1 clip',exact:true}).waitFor()
    const p = await loadProject()
    const verse = p.lanes[0].id
    const previousOffset = p.sources[verse].offset || 0
    const nudge = async (direction, expected) => {
      const saved = page.waitForResponse(response => response.url().endsWith('/offset') && response.request().method()==='PATCH')
      await page.getByRole('button',{name:`Nudge clip ${direction} by 10 ms`}).click()
      assert.equal((await saved).status(),200)
      await page.waitForFunction(ms=>document.querySelector('[aria-label="Clip start offset"]').textContent===ms+' ms',Math.round(expected*1000))
      assert.equal(Math.round((await loadProject()).sources[verse].offset*1000),Math.round(expected*1000))
    }
    await nudge('earlier',previousOffset-.01)
    await nudge('later',previousOffset)
    await page.getByRole('button',{name:'Add track',exact:true}).click()
    await options.getByRole('button',{name:'Hook',exact:true}).click()
    await page.getByRole('button',{name:'Upload',exact:true}).waitFor()
    await upload()
    await page.getByRole('button',{name:'Select Hook clip',exact:true}).waitFor()
    await page.getByRole('button',{name:'Mute Hook'}).click()
    await scrubber.focus()
    await page.keyboard.press('Home')
    const previouslyStarted = await page.evaluate(()=>window.mixSources.length)
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(count=>window.mixSources.length===count+3, previouslyStarted)
    const started = await page.evaluate(count=>window.mixSources.slice(count),previouslyStarted)
    assert.ok(Math.abs(started[0].gain-.62)<.001)
    assert.equal(started[1].gain,1)
    assert.equal(started[2].gain,0)
    assert.equal(started[0].when,started[2].when)
    assert.ok(Math.abs(started[1].when-started[0].when-Math.max(0, previousOffset))<.002)
    assert.ok(Math.abs(started[1].offset-Math.max(0,-previousOffset))<.002)
    await page.waitForFunction(()=>Number(document.querySelector('[aria-label="Playhead position"]').value)>.05)
    await page.getByRole('button',{name:'Solo Hook'}).click()
    await page.getByRole('button',{name:'Mute Hook'}).click()
    await page.waitForFunction(count=>window.mixSources.slice(count).every((source,index)=>
      Math.abs(source.liveGain-(index===2 ? 1 : 0))<.01),previouslyStarted)
    await page.getByRole('button',{name:'Select Hook for playback'}).click()
    await page.getByRole('slider',{name:'Selected track volume'}).focus()
    await page.keyboard.press('Home')
    await page.getByRole('button',{name:'Arrangement',exact:true}).click()
    await page.getByRole('button',{name:'Solo Hook'}).click()
    await scrubber.focus()
    await page.keyboard.press('Home')
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(count=>window.mixSources.length>=count+6,previouslyStarted)
    assert.equal(await page.evaluate(()=>window.mixSources.at(-1).gain),0)
    await scrubber.focus()
    await page.keyboard.press('ArrowRight')
    await page.waitForFunction(count=>window.mixSources.length>=count+9,previouslyStarted)
    await page.getByRole('button',{name:'Pause',exact:true}).click()
    assert.ok(await page.evaluate(count=>window.mixSources.slice(count).every(source=>source.stopped),previouslyStarted))
    const produce = page.getByRole('button',{name:'Produce My Song'})
    await page.getByText('Reference & accompaniment',{exact:true}).click()
    await page.getByLabel('Authorized reference recording').setInputFiles(voice)
    await page.locator('.producer-options').getByText(path.basename(voice),{exact:true}).waitFor()
    await page.locator('#producer-prompt').fill('more reverb, drop the beat at 0:01')
    const generated = captureMode === 'upload-layers'
    if (generated) {
      await page.getByText('Generated vocal layers', {exact:true}).click()
      assert.equal(await page.locator('.layer-options input:checked').count(),0)
      await page.getByRole('checkbox', {name:'Highs',exact:true}).check()
      await page.getByRole('checkbox', {name:'Harmonies',exact:true}).check()
      await page.getByLabel('Source vocal').selectOption({label:'Hook'})
    }
    await produce.click()
    await page.getByText('Clean mix · v1').waitFor({timeout:45000})
    assert.equal(await page.locator('.clip svg').count(),generated ? 5 : 3)
    if (generated) {
      await page.getByRole('button',{name:'Use this style in new projects'}).click()
      await page.getByText('Clean is your default style.',{exact:true}).waitFor()
      await page.getByRole('button',{name:'Select Harmonies clip',exact:true}).click()
      await page.getByRole('button',{name:'Play',exact:true}).click()
      await page.waitForFunction(()=>document.querySelector('audio').currentTime>0.15)
      await page.getByRole('button',{name:'Pause',exact:true}).click()
    }
    await page.getByRole('button',{name:'Arrangement',exact:true}).click()
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(()=>Number(document.querySelector('[aria-label="Playhead position"]').value)>.15)
    await page.getByRole('button',{name:'Produced',exact:true}).click()
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(()=>document.querySelector('audio').currentTime>0.15)
    await page.getByRole('button',{name:'Mute Verse 1'}).click()
    await page.getByRole('button',{name:'Solo Instrumental'}).click()
    await page.locator('#gain').focus()
    await page.keyboard.press('ArrowLeft')
    await page.getByRole('button',{name:'Apply mix'}).click()
    await page.getByText('Clean mix · v2').waitFor({timeout:45000})
    await page.getByRole('button',{name:'Export',exact:false}).click()
    for (const [format, label] of [['wav','WAV'],['mp3','MP3']]) {
      const link = page.getByRole('link',{name:new RegExp(label)})
      const href = await link.getAttribute('href')
      const [download] = await Promise.all([page.waitForEvent('download'), link.click()])
      const filename = path.join(output,'master.'+format)
      await download.saveAs(filename)
      assert.ok(fs.statSync(filename).size > 1024)
      const foreign = await browser.newContext()
      assert.equal((await foreign.request.get(root+href)).status(),404)
      await foreign.close()
    }
    await page.getByRole('button',{name:/Clean mix · v1/}).click()
    await page.waitForFunction(()=>document.querySelector('.versions li:last-child button')?.disabled)
    await page.reload()
    await page.getByText('Clean mix · v1').waitFor()
    await page.screenshot({path:path.join(output,'mobile.png'),fullPage:true})
    await page.getByRole('button',{name:'Projects',exact:true}).click()
    await page.getByRole('button',{name:'Delete current project'}).click()
    await page.getByRole('button',{name:/Permanently delete/}).click()
    await page.getByRole('dialog').waitFor({state:'hidden'})
    const saved=await (await ctx.request.get(root+'/api/projects')).json()
    assert.equal(saved.projects.length,0)
    assert.deepEqual(errors,[])
    console.log(type.name(), 'passed', record ? 'microphone fixture' : 'real speech upload', 'and mobile produce/mix/export/delete', output)
  } finally { await browser.close() }
}
const check = engine === 'webkit' ? run(webkit,{headless:true,executablePath:process.env.TWNN_WEBKIT_BIN},false) :
  run(chromium,{headless:true,executablePath:process.env.TWNN_CHROMIUM_BIN,args:['--no-sandbox','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+path.resolve(voice)]},captureMode !== 'upload' && captureMode !== 'upload-layers')
check.catch(e=>{console.error(e);process.exitCode=1})
