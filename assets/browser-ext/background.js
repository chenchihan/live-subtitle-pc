// 按一下圖示：開始聽目前分頁；在同一個分頁再按：停止；在別的分頁按：換成聽那一個。
const getTab = async () => (await chrome.storage.session.get("tab")).tab ?? null;

async function stop() {
  const tab = await getTab();
  await chrome.storage.session.remove("tab");
  if (await chrome.offscreen.hasDocument()) await chrome.offscreen.closeDocument();
  if (tab !== null) chrome.action.setBadgeText({ tabId: tab, text: "" }).catch(() => {});
}

function badge(tab, on) {
  chrome.action.setBadgeText({ tabId: tab, text: on ? "ON" : "…" }).catch(() => {});
  chrome.action.setBadgeBackgroundColor({ tabId: tab, color: on ? "#2E7D32" : "#E0A800" }).catch(() => {});
}

let busy = false;
async function toggle(tab) {
  if (busy) return;
  busy = true;
  try {
    const old = await getTab();
    await stop();
    if (old === tab.id) return;
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id });
    await chrome.offscreen.createDocument({
      url: "offscreen.html", reasons: ["USER_MEDIA"], justification: "擷取分頁聲音，送到本機的字幕程式"
    });
    await chrome.storage.session.set({ tab: tab.id });
    badge(tab.id, false);
    const r = await chrome.runtime.sendMessage({ to: "offscreen", streamId, title: tab.title || "" });
    if (!r?.ok) throw new Error(r?.error || "無法擷取");
  } catch (e) {
    console.error(e);
    await stop();
    chrome.action.setBadgeText({ tabId: tab.id, text: "X" }).catch(() => {});
  } finally {
    busy = false;
  }
}

chrome.action.onClicked.addListener(toggle);
chrome.tabs.onRemoved.addListener(async id => { if (id === await getTab()) stop(); });
// 分頁換頁後圖示上的字會被清掉，補回來
chrome.tabs.onUpdated.addListener(async (id, info) => {
  if (info.status === "complete" && id === await getTab()) chrome.runtime.sendMessage({ to: "offscreen", ask: true }).catch(() => {});
});
chrome.runtime.onMessage.addListener(m => {
  if (m.to !== "background") return;
  if (m.ended) stop();
  else getTab().then(t => t !== null && badge(t, m.connected));
});
