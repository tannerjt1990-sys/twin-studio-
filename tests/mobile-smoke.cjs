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
    await ctx.addInitScript((record) => {
      window.uploadFields = []
      const fetchResource = window.fetch.bind(window)
      window.fetch = async (url, options) => {
        const upload = options?.body instanceof FormData && typeof url === 'string' && url.includes('/source/vocal-')
        if (upload) {
          window.uploadFields.push({
            monitor:options.body.get('monitor'), beatPosition:options.body.get('beat_position'), tracks:options.body.get('monitor_tracks'),
          })
        }
        const response = await fetchResource(url,options)
        if (!response.ok || !url.includes('/jobs/') || !(window.measuredSyncFixture || window.noiseFixture)) return response
        const result = await response.clone().json()
        const project = result.project
        if (!project) return response
        const clip = project.sources[project.lanes.at(-1).id]
        if (window.measuredSyncFixture) clip.sync = {method:'measured',correction_ms:-35}
        if (window.noiseFixture) clip.processing.noise_floor_db = -19
        window.measuredSyncFixture = window.noiseFixture = false
        return new Response(JSON.stringify(result),{status:response.status, headers:response.headers})
      }
      if (record) {
        window.captureRequests = []
        const devices = navigator.mediaDevices
        const capture = devices.getUserMedia.bind(devices)
        let headset = false
        window.setHeadset = value => {
          headset = value
          devices.dispatchEvent(new Event('devicechange'))
        }
        devices.enumerateDevices = async () => [{kind:'audioinput', label:headset ? 'AirPods' : 'Built-in Microphone'}]
        devices.getUserMedia = async constraints => {
          window.captureRequests.push(constraints.audio)
          const stream = await capture(constraints)
          window.micTrack = stream.getAudioTracks()[0]
          return stream
        }
        const session = new EventTarget()
        window.audioRoutes = []
        Object.defineProperty(session, 'type', {set(value) { window.audioRoutes.push(value) }})
        Object.defineProperty(navigator, 'audioSession', {value:session, configurable:true})
      }
      const Audio = window.AudioContext || window.webkitAudioContext
      const connectAnalyser = AnalyserNode.prototype.connect
      AnalyserNode.prototype.connect = function (output, ...args) {
        window.meterOutput = output
        return connectAnalyser.call(this, output, ...args)
      }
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
          entry = {when, offset, duration:source.buffer.duration, gain:gain.value, get liveGain() { return gain.value }, stopped:false}
          window.mixSources.push(entry)
          return start.call(this, when, offset)
        }
        source.stop = function (...args) {
          entry.stopped = true
          return stop.apply(this, args)
        }
        return source
      }
    }, record)
    const page = await ctx.newPage()
    const errors=[]; page.on('pageerror',e=>errors.push(e.message))
    await page.goto(root)
    await page.getByRole('button',{name:'Add vocal track'}).waitFor()
    assert.equal(await page.locator('.track-select').count(),1)
    assert.match(await page.locator('.track-select').first().innerText(),/Instrumental/)
    const viewport = await page.evaluate(() => ({
      width:document.documentElement.clientWidth,
      scrollWidth:document.documentElement.scrollWidth,
      innerWidth:window.innerWidth,
    }))
    assert.ok(viewport.scrollWidth <= viewport.width, JSON.stringify(viewport))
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
    const cleaned = () => page.waitForResponse(async response =>
      response.url().includes('/jobs/') && response.request().method()==='GET' &&
      response.ok() && (await response.json()).status==='complete')
    const recordingRoute = page.getByLabel('Recording mode')
    if (record) {
      assert.equal(await recordingRoute.inputValue(),'speaker')
      await page.evaluate(()=>window.setHeadset(true))
      await page.waitForFunction(()=>document.querySelector('.capture-route select').value==='headphones')
      await page.evaluate(()=>window.setHeadset(false))
      await page.waitForFunction(()=>document.querySelector('.capture-route select').value==='speaker')
      await recordingRoute.selectOption('headphones')
      const capture = async (monitor, interrupted = false, expectedGain = 1) => {
        await scrubber.focus()
        await page.keyboard.press('Home')
        for (let i=0;i<20;i++) await page.keyboard.press('ArrowRight')
        const previouslyStarted = await page.evaluate(()=>window.mixSources.length)
        await page.getByRole('button',{name:'Record',exact:true}).click()
        await page.getByRole('button',{name:'Stop recording'}).waitFor()
        await page.waitForFunction(count=>window.mixSources.length===count+1 && !window.mixSources.at(-1).stopped,previouslyStarted)
        const monitorGain = await page.evaluate(()=>window.mixSources.at(-1).gain)
        assert.ok(Math.abs(monitorGain-expectedGain)<.001, `Monitor gain ${monitorGain}, expected ${expectedGain}`)
        await page.waitForFunction(()=>document.querySelector('meter')?.value>.005)
        assert.equal(await page.evaluate(()=>window.meterOutput.gain.value),0)
        await page.waitForTimeout(1100)
        const saved = cleaned()
        if (interrupted) await page.evaluate(()=>window.micTrack.dispatchEvent(new Event('ended')))
        else await page.getByRole('button',{name:'Stop recording'}).click()
        const response = await saved
        assert.equal(response.status(),200,await response.text())
        const fields = await page.evaluate(()=>window.uploadFields.at(-1))
        assert.equal(fields.monitor,monitor)
        assert.ok(Math.abs(Number(fields.beatPosition)-.2)<.12)
        assert.equal(await page.evaluate(()=>window.captureRequests.at(-1).echoCancellation),monitor==='speaker')
        await page.waitForFunction(()=>window.audioRoutes.slice(-2).join(',')==='playback,auto')
        if (interrupted) await page.getByText(/Recording interrupted/).waitFor()
        const result = (await response.json()).project
        return result.sources[result.lanes[0].id].offset || 0
      }
      await page.evaluate(()=>{window.noiseFixture = true})
      const before = await capture('headphones')
      await page.getByText('This take sounds like the beat played out loud. Record in Speaker mode for cleanup.',{exact:true}).waitFor()
      await page.getByRole('button',{name:'Recording settings'}).click()
      await page.getByLabel('Latency (ms)').fill('240')
      await page.getByRole('button',{name:'Save settings'}).click()
      const adjusted = await capture('headphones')
      assert.ok(Math.abs(adjusted-before-.24)<.09, `Saved offset changed by ${adjusted-before}s`)
      assert.equal(await page.evaluate(()=>localStorage.getItem('twnn-recording-latency-ms')),'240')
      await recordingRoute.selectOption('speaker')
      const beatGain = (await loadProject()).sources.instrumental.suggested_gain
      const reducedGain = Math.floor(beatGain * 50) / 100
      await page.getByRole('button',{name:'Select Instrumental clip'}).click()
      await page.locator('#gain').fill(String(reducedGain))
      await page.getByRole('button',{name:'Select Verse 1 clip'}).click()
      await capture('speaker',true,reducedGain / beatGain)
      await page.evaluate(()=>window.setHeadset(true))
      assert.equal(await recordingRoute.inputValue(),'speaker')
      assert.equal(await page.evaluate(()=>localStorage.getItem('twnn-recording-mode')),'speaker')
    } else {
      const saved = cleaned()
      await upload()
      assert.equal((await saved).status(),200)
      assert.deepEqual(await page.evaluate(()=>window.uploadFields.at(-1)),{monitor:'none',beatPosition:null,tracks:null})
    }
    await page.getByRole('button',{name:'Select Verse 1 clip',exact:true}).waitFor()
    const p = await loadProject()
    const verse = p.lanes[0].id
    const previousOffset = p.sources[verse].offset || 0
    if (!record) {
      const handle = await page.getByRole('button',{name:'Drag vocal to move'}).boundingBox()
      const moved = page.waitForResponse(res=>res.url().endsWith('/take') && res.status()===200)
      await page.mouse.move(handle.x+10,handle.y+10)
      await page.mouse.down()
      await page.mouse.move(handle.x+52,handle.y+10,{steps:5})
      await page.mouse.up()
      const newOffset = (await (await moved).json()).sources[verse].offset
      assert.ok(newOffset>1)
      const undone = page.waitForResponse(res=>res.url().endsWith('/take') && res.status()===200)
      await page.getByRole('button',{name:'Undo move'}).click()
      assert.equal((await (await undone).json()).sources[verse].offset,previousOffset)
    }
    if (record) {
      assert.equal(p.takes[verse].length,3)
      for (const take of [p.takes[verse][0],p.takes[verse][2]]) {
        const changed = page.waitForResponse(res=>res.url().endsWith('/take') && res.status()===200)
        await page.getByLabel('Active take').selectOption(take.url)
        assert.equal((await (await changed).json()).sources[verse].url,take.url)
      }
    }
    for (const [label,url] of [['Raw',p.sources[verse].raw_url],['Cleaned',p.sources[verse].url]]) {
      await page.getByRole('button',{name:label,exact:true}).click()
      assert.equal(await page.locator('audio').getAttribute('src'),url)
      await page.getByRole('button',{name:'Play',exact:true}).click()
      await page.waitForFunction(()=>document.querySelector('audio').currentTime>.02)
      await page.getByRole('button',{name:'Pause',exact:true}).click()
    }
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
    if (record) {
      const overdub = page.getByLabel('Hear other vocals while recording')
      await recordingRoute.selectOption('headphones')
      await overdub.check()
      // Keep the headphone preference on while switching routes with an audible verse.
      await recordingRoute.selectOption('speaker')
      assert.ok(await overdub.isEnabled())
      assert.ok(await overdub.isChecked())
      await page.getByRole('button',{name:'Return to start'}).click()
      const speakerStart = await page.evaluate(()=>window.mixSources.length)
      await page.getByRole('button',{name:'Record',exact:true}).click()
      await page.getByRole('button',{name:'Stop recording'}).waitFor()
      await page.waitForTimeout(1200)
      const speakerSave = cleaned()
      await page.getByRole('button',{name:'Stop recording'}).click()
      const speakerResult = await speakerSave
      assert.equal(speakerResult.status(),200)
      const speakerSources = await page.evaluate(start=>window.mixSources.slice(start),speakerStart)
      assert.equal(speakerSources.length,2,'Speaker overdub plays only the beat and verse')
      const sent = await page.evaluate(()=>window.uploadFields.at(-1))
      assert.equal(sent.monitor,'speaker')
      assert.equal(sent.tracks,verse)
      assert.ok(Math.abs(speakerSources[0].duration-(await speakerResult.json()).project.sources.instrumental.duration)<.05)
      await recordingRoute.selectOption('headphones')
      assert.ok(await overdub.isChecked())
      await page.getByRole('button',{name:'Return to start'}).click()
      const firstSource = await page.evaluate(()=>window.mixSources.length)
      await page.getByRole('button',{name:'Record',exact:true}).click()
      await page.waitForFunction(start=>window.mixSources.length===start+2,firstSource)
      const monitored = await page.evaluate(start=>window.mixSources.slice(start),firstSource)
      assert.ok(Math.abs(monitored[1].when-monitored[0].when-Math.max(previousOffset,0))<.002)
      await page.waitForTimeout(1200)
      await page.route('**/source/vocal-*',route=>route.fulfill({status:503,json:{detail:'Test interrupted save'}}),{times:1})
      await page.getByRole('button',{name:'Stop recording'}).click()
      await page.getByRole('button',{name:'Download take'}).waitFor()
      await page.getByRole('button',{name:'Dismiss error'}).click()
      const retried = cleaned()
      await page.getByRole('button',{name:'Retry save'}).click()
      await retried
      assert.equal(await page.evaluate(()=>window.uploadFields.at(-1).tracks),null)
      await page.getByLabel('Active take').waitFor()
      const hook = (await loadProject()).lanes[1].id
      await page.getByLabel('Active take').selectOption((await loadProject()).takes[hook][0].url)
      await page.getByRole('button',{name:'Move to cursor'}).click()
      await page.waitForFunction(()=>document.querySelector('[aria-label="Clip start offset"]').textContent==='0 ms')
    }
    await page.getByRole('button',{name:'Mute Hook'}).click()
    await scrubber.focus()
    await page.keyboard.press('Home')
    const previouslyStarted = await page.evaluate(()=>window.mixSources.length)
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(count=>window.mixSources.length===count+3, previouslyStarted)
    const started = await page.evaluate(count=>window.mixSources.slice(count),previouslyStarted)
    await page.getByRole('button',{name:'Select Verse 1 clip'}).click()
    assert.ok(await page.getByRole('button',{name:'Pause',exact:true}).isVisible())
    const previewSources = (await loadProject()).sources
    assert.ok(Math.abs(started[0].gain-(record ? Math.floor(previewSources.instrumental.suggested_gain * 50) / 100 : previewSources.instrumental.suggested_gain))<.001)
    assert.equal(started[1].gain,previewSources[verse].suggested_gain)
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
    const rendered = await loadProject()
    assert.equal(rendered.active.channels.find(channel=>channel.track===rendered.lanes[1].id).gain,0)
    await page.getByRole('button',{name:'Mixer',exact:true}).click()
    await page.getByRole('button',{name:'Return to start'}).click()
    const mixerStart = await page.evaluate(()=>window.mixSources.length)
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(count=>window.mixSources.length===count,mixerStart+rendered.active.channels.length)
    await page.getByRole('button',{name:'Mute Verse 1'}).click()
    await page.waitForFunction(start=>window.mixSources[start+1].liveGain<.001,mixerStart)
    await page.getByRole('button',{name:'Mute Verse 1'}).click()
    await page.getByRole('button',{name:'Produced',exact:true}).click()
    if (generated) {
      await page.getByRole('button',{name:'Use this style in new projects'}).click()
      await page.getByText('Clean is your default style.',{exact:true}).waitFor()
      await page.getByRole('button',{name:'Select Harmonies clip',exact:true}).click()
      await page.getByRole('button',{name:'Play',exact:true}).click()
      await page.waitForFunction(()=>document.querySelector('audio').currentTime>0.15)
      await page.getByRole('button',{name:'Pause',exact:true}).click()
    }
    const beforePreview = await page.evaluate(()=>window.mixSources.length)
    await scrubber.focus()
    await page.keyboard.press('Home')
    await page.getByRole('button',{name:'Arrangement',exact:true}).click()
    await page.getByRole('button',{name:'Play',exact:true}).click()
    await page.waitForFunction(()=>Number(document.querySelector('[aria-label="Playhead position"]').value)>.15)
    const previewGains = await page.evaluate(start=>window.mixSources.slice(start).map(source=>source.gain),beforePreview)
    assert.equal(previewGains[1],previewSources[verse].suggested_gain)
    assert.equal(previewGains[2],previewSources[(await loadProject()).lanes[1].id].suggested_gain)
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
    const originalProject = await loadProject()
    await page.evaluate(()=>{window.measuredSyncFixture = true})
    await page.getByRole('button',{name:'Add track',exact:true}).click()
    await options.getByRole('button',{name:'Verse 2',exact:true}).click()
    await upload()
    await page.getByRole('button',{name:'Select Verse 2 clip',exact:true}).waitFor()
    await page.getByText('Synced from beat',{exact:true}).waitFor()
    const latencyBeforeSync = await page.evaluate(()=>Number(localStorage.getItem('twnn-recording-latency-ms')))
    await page.getByRole('button',{name:'Apply speaker-measured -35 ms to latency'}).click()
    assert.equal(await page.evaluate(()=>Number(localStorage.getItem('twnn-recording-latency-ms'))),latencyBeforeSync-35)
    const updatedProject = await loadProject()
    assert.equal(updatedProject.active.id, originalProject.active.id)
    assert.equal(updatedProject.mix_stale,true)
    assert.equal(await page.getByRole('button',{name:'Export',exact:false}).isEnabled(),true)
    const newer = updatedProject.lanes.at(-1).id
    await page.getByRole('button',{name:/Clean mix · v1/}).click()
    await page.waitForFunction(()=>document.querySelector('.versions li:last-child button')?.disabled)
    await page.reload()
    await page.getByText('Clean mix · v1').waitFor()
    assert.equal((await loadProject()).sources[newer].raw_url,updatedProject.sources[newer].raw_url)
    await page.getByRole('button',{name:'Select Verse 2 clip',exact:true}).click()
    await page.getByRole('button',{name:'Nudge clip later by 10 ms'}).click()
    await page.waitForFunction(()=>document.querySelector('[aria-label="Clip start offset"]').textContent==='10 ms')
    assert.equal((await loadProject()).mix_stale,true)
    assert.equal(await page.getByRole('button',{name:'Export',exact:false}).isEnabled(),true)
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
