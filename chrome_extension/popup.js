const connEl = document.getElementById("conn");
const detailEl = document.getElementById("detail");
const btnGrab = document.getElementById("btnGrab");
const btnTestMic = document.getElementById("btnTestMic");
const btnSave = document.getElementById("btnSave");
const selInput = document.getElementById("selInput");
const selMic = document.getElementById("selMic");
const selConfirm = document.getElementById("selConfirm");

function refreshStatus() {
  chrome.runtime.sendMessage({ type: "BRIDGE_STATUS" }, (resp) => {
    if (!resp || !resp.ok || !resp.data?.ok) {
      connEl.textContent = "● 未連上本機 LiaoTian Voice";
      connEl.className = "status err";
      detailEl.textContent = "請先啟動 LiaoTian Voice v1.5.0";
      return;
    }
    const st = resp.data.status || {};
    if (st.connected) {
      connEl.textContent = `● 已連線（通義千問 · v${st.version || "1.4.1"}）`;
      connEl.className = "status ok";
      const lg = st.logged_in === true ? "已登入" : st.logged_in === false ? "未登入" : "已連線";
      detailEl.textContent = `狀態：${lg}`;
    } else {
      connEl.textContent = "● 本機服務執行中，未偵測到千問分頁";
      connEl.className = "status warn";
      detailEl.textContent = "請開啟 https://chat.qwen.ai/";
    }
  });
}

btnGrab.addEventListener("click", () => {
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    const tab = tabs && tabs[0];
    if (!tab || !tab.id) return;
    chrome.tabs.sendMessage(tab.id, { type: "POPUP_GRAB_LATEST" }, (resp) => {
      if (resp && resp.ok) {
        detailEl.textContent = `已回傳（${resp.length} 字）：${resp.preview}`;
      } else {
        detailEl.textContent = resp?.error || "請先重新整理 chat.qwen.ai 分頁";
      }
    });
  });
});

btnTestMic.addEventListener("click", () => {
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    const tab = tabs && tabs[0];
    if (!tab || !tab.id) return;
    chrome.tabs.sendMessage(tab.id, { type: "POPUP_TEST_MIC" }, (resp) => {
      if (resp && resp.ok) {
        detailEl.textContent = `${resp.mic} | 目前：${resp.user_msg || ""}`;
      } else {
        detailEl.textContent = resp?.error || "請先重新整理 chat.qwen.ai 分頁";
      }
    });
  });
});

chrome.storage.local.get(["customSelectors"], (res) => {
  const s = res?.customSelectors || {};
  selInput.value = s.qwenInput || "";
  selMic.value = s.qwenMic || "";
  selConfirm.value = s.qwenConfirm || "";
});

btnSave.addEventListener("click", () => {
  chrome.storage.local.set(
    {
      customSelectors: {
        qwenInput: selInput.value.trim(),
        qwenMic: selMic.value.trim(),
        qwenConfirm: selConfirm.value.trim(),
      },
    },
    () => {
      detailEl.textContent = "已儲存自訂選擇器 ✓";
    }
  );
});

refreshStatus();
