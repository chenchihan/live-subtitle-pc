const URL_WS = "ws://127.0.0.1:47632";
let ws = null, title = "";

const report = () => chrome.runtime.sendMessage({ to: "background", connected: ws?.readyState === 1 }).catch(() => {});

function connect() {  // 字幕程式還沒開或重新啟動時，每 2 秒重連
  ws = new WebSocket(URL_WS);
  ws.onopen = () => { ws.send(JSON.stringify({ title })); report(); };
  ws.onclose = () => { report(); setTimeout(connect, 2000); };
}

async function start(streamId) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId } }
  });
  stream.getAudioTracks()[0].onended = () => chrome.runtime.sendMessage({ to: "background", ended: true });
  // 擷取後瀏覽器會把分頁靜音，要自己接回喇叭（原音質）
  const play = new AudioContext();
  play.createMediaStreamSource(stream).connect(play.destination);
  // 另一路轉成 16kHz 單聲道給辨識用
  const rec = new AudioContext({ sampleRate: 16000 });
  await rec.audioWorklet.addModule("worklet.js");
  const node = new AudioWorkletNode(rec, "pcm", { numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
  node.port.onmessage = e => { if (ws?.readyState === 1 && ws.bufferedAmount < 64000) ws.send(e.data); };
  rec.createMediaStreamSource(stream).connect(node);
  connect();
}

chrome.runtime.onMessage.addListener((m, _s, reply) => {
  if (m.to !== "offscreen") return;
  if (m.ask) { report(); return; }
  title = m.title;
  start(m.streamId).then(() => reply({ ok: true }), e => reply({ ok: false, error: String(e) }));
  return true;
});
