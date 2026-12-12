// Microphone capture profiles for the recording engine. Owned by the audio engine (see ENGINE_CONTRACT.md).
//
// speaker:    the beat plays from the phone's loudspeaker. Ask the browser for its echo-cancelled input.
//             On iPhone 16 models with iOS 27, WebKit keeps output on the loudspeaker only while echo
//             cancellation is on (WebKit bug 326286; clean on iOS 27.2). The server removes what remains.
// headphones: the beat plays in headphones, so nothing leaks. Use the raw input for the most natural tone.

export type RecordingMode = 'speaker' | 'headphones'

export function captureConstraints(mode: RecordingMode): MediaStreamConstraints {
  const common = {channelCount: {ideal: 1}, sampleRate: {ideal: 48000}, noiseSuppression: false}
  return {audio: mode === 'speaker'
    ? {...common, echoCancellation: true, autoGainControl: true}
    : {...common, echoCancellation: false, autoGainControl: false}}
}

const HEADPHONE_INPUT = /headphone|headset|airpods|earpods|earbuds|beats|buds|bluetooth|usb|lightning|external/i

// Input labels come from navigator.mediaDevices.enumerateDevices() after permission is granted.
// A headset microphone appears as its own input on iOS; the built-in one is named "iPhone Microphone".
export function defaultRecordingMode(inputLabels: string[]): RecordingMode {
  return inputLabels.some(label => HEADPHONE_INPUT.test(label)) ? 'headphones' : 'speaker'
}
