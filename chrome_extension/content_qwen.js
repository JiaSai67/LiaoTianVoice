(() => {
  if (window.__liaotianQwenLoaded) return;
  window.__liaotianQwenLoaded = true;

  const EXT_VERSION = "1.4.1";
  const SITE_ID = "qwen";
  const HEARTBEAT_MS = 1200;
  const ARMED_POLL_MS = 120;
  const INTERIM_POLL_MS = 100;
  // 按下確認 ✓ 後等待 Qwen 結束錄音並把最終文字寫入 textarea，穩定 700ms 後抓取並清空（防吞尾字）
  const DEBOUNCE_MS = 700;
  // 若按結束後 2200ms 仍完全沒有文字（誤觸未講話），主動回報 no_speech 立即解除等待
  const EMPTY_WAIT_MS = 2200;

  let voiceActive = false;
  let autoGrabArmed = false;
  let armedPollTimer = null;
  let interimPollTimer = null;
  let lastInterimSent = "";
  let captureTimer = null;
  let noSpeechTimer = null;
  let currentRoundId = 0;
  let resultSentForRound = -1;
  let baselineInputText = "";
  let lastObservedText = "";
  let lastError = "";
  let cmdChain = Promise.resolve();
  let customSelectors = {
    qwenInput: "",
    qwenMic: "",
    qwenConfirm: "",
    qwenCancel: "",
  };

  if (chrome?.storage?.local) {
    chrome.storage.local.get(["customSelectors"], (res) => {
      if (res && res.customSelectors && typeof res.customSelectors === "object") {
        customSelectors = { ...customSelectors, ...res.customSelectors };
      }
    });
    chrome.storage.onChanged.addListener((changes) => {
      if (changes.customSelectors && changes.customSelectors.newValue) {
        customSelectors = { ...customSelectors, ...changes.customSelectors.newValue };
      }
    });
  }

  function sendBg(type, payload) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type, payload }, (resp) => {
          if (chrome.runtime?.lastError) resolve({ ok: false, error: chrome.runtime.lastError.message });
          else resolve(resp || { ok: false });
        });
      } catch (e) {
        resolve({ ok: false, error: String(e) });
      }
    });
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function isVisible(el) {
    if (!el || !(el instanceof HTMLElement)) return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const s = window.getComputedStyle(el);
    return s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  }

  function describeEl(el) {
    if (!el) return "null";
    const id = el.id ? `#${el.id}` : "";
    const aria = el.getAttribute("aria-label") || el.getAttribute("title") || "";
    const cls = (el.className || "").toString().split(/\s+/).filter(Boolean).slice(0, 2).join(".");
    const r = el.getBoundingClientRect();
    return `${el.tagName}${id}${aria ? `[aria=${aria}]` : ""}${cls ? `.${cls}` : ""} (${Math.round(r.left)},${Math.round(r.top)} ${Math.round(r.width)}x${Math.round(r.height)})`;
  }

  function highlightElement(el, color = "#00a8ff") {
    if (!el) return;
    const prev = el.style.outline;
    el.style.outline = `3px solid ${color}`;
    setTimeout(() => { el.style.outline = prev; }, 1100);
  }

  function triggerClick(el) {
    if (!el) return;
    const btn = el.closest?.('button, [role="button"]') || el;
    const target = btn && isVisible(btn) ? btn : el;
    const r = target.getBoundingClientRect();
    const base = {
      bubbles: true,
      cancelable: true,
      composed: true,
      view: window,
      clientX: r.left + r.width / 2,
      clientY: r.top + r.height / 2,
      button: 0,
    };
    try {
      if (typeof PointerEvent !== "undefined") {
        target.dispatchEvent(new PointerEvent("pointerdown", { ...base, pointerId: 1, pointerType: "mouse", isPrimary: true }));
      }
    } catch (_e) {}
    target.dispatchEvent(new MouseEvent("mousedown", base));
    try {
      if (typeof PointerEvent !== "undefined") {
        target.dispatchEvent(new PointerEvent("pointerup", { ...base, pointerId: 1, pointerType: "mouse", isPrimary: true }));
      }
    } catch (_e) {}
    target.dispatchEvent(new MouseEvent("mouseup", base));
    if (typeof target.click === "function") target.click();
  }

  function findInputElement() {
    if (customSelectors.qwenInput) {
      const c = document.querySelector(customSelectors.qwenInput);
      if (c && isVisible(c)) return c;
    }
    const selectors = [
      "textarea.message-input-textarea",
      "div.message-input-editor textarea",
      "div.message-input-container textarea",
      "textarea",
    ];
    for (const sel of selectors) {
      const list = Array.from(document.querySelectorAll(sel)).filter(isVisible);
      if (list.length > 0) {
        list.sort((a, b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom);
        return list[0];
      }
    }
    return null;
  }

  function readInputText(el) {
    if (!el) return "";
    if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") return (el.value || "").trim();
    return (el.innerText || el.textContent || "").replace(/\u200b/g, "").trim();
  }

  // React 安全清空：Qwen 的 textarea 只改 value = "" 不會讓傳送鍵切回麥克風，需同步重置 _valueTracker 並觸發 input/change
  function clearInputElement(el) {
    if (!el) return;
    el.focus();
    if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") {
      const prev = el.value;
      const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(el, "");
      else el.value = "";
      if (el._valueTracker && typeof el._valueTracker.setValue === "function") {
        el._valueTracker.setValue(prev);
      }
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      // 若傳送鍵仍在，補一次選取刪除＋Backspace 確保 React 狀態同步
      if (findSendButton()) {
        try {
          el.value = " ";
          if (typeof el.select === "function") el.select();
          document.execCommand("delete", false);
        } catch (_e) {}
        el.dispatchEvent(new KeyboardEvent("keydown", { key: "Backspace", code: "Backspace", keyCode: 8, which: 8, bubbles: true, cancelable: true }));
        el.dispatchEvent(new KeyboardEvent("keyup", { key: "Backspace", code: "Backspace", keyCode: 8, which: 8, bubbles: true, cancelable: true }));
      }
      return;
    }
    el.textContent = "";
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function findMicButton() {
    if (customSelectors.qwenMic) {
      const c = document.querySelector(customSelectors.qwenMic);
      if (c && isVisible(c)) return c;
    }
    const selectors = [
      "#voice-input-button",
      'button.record-btn[aria-label="Voice Input"]',
      "div.record-btn-container button",
      "button.record-btn",
      'button[aria-label="Voice Input"]',
      'button[aria-label="語音輸入"]',
      'button[aria-label="语音输入"]',
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && isVisible(el)) return el;
    }
    return null;
  }

  function findSendButton() {
    const selectors = [
      "div.chat-prompt-send-button button.send-button",
      "button.send-button",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && isVisible(el)) return el;
    }
    return null;
  }

  function findConfirmButton() {
    if (customSelectors.qwenConfirm) {
      const c = document.querySelector(customSelectors.qwenConfirm);
      if (c && isVisible(c)) return c;
    }
    const selectors = [
      "div.pc-voice-recording-controls button.button-confirm",
      "button.button-confirm",
      'div.pc-voice-recording-controls button[aria-label="確認"]',
      'div.pc-voice-recording-controls button[aria-label="确认"]',
      'div.pc-voice-recording-controls button[aria-label="Confirm"]',
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && isVisible(el)) return el;
    }
    return null;
  }

  function findCancelButton() {
    if (customSelectors.qwenCancel) {
      const c = document.querySelector(customSelectors.qwenCancel);
      if (c && isVisible(c)) return c;
    }
    const selectors = [
      "div.pc-voice-recording-controls button.button-cancel",
      "button.button-cancel",
      'div.pc-voice-recording-controls button[aria-label="取消"]',
      'div.pc-voice-recording-controls button[aria-label="Cancel"]',
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && isVisible(el)) return el;
    }
    return null;
  }

  function isRecordingUI() {
    if (findConfirmButton() || findCancelButton()) return true;
    const rec = document.querySelector(
      "div.message-input-container-recording, div.pc-voice-recording-controls, div.pc-voice-recording"
    );
    return Boolean(rec && isVisible(rec));
  }

  function detectLoggedIn() {
    if (findMicButton() || isRecordingUI()) return true;
    const buttons = Array.from(document.querySelectorAll("button, a"));
    const hasLoginBtn = buttons.some((el) => {
      if (!isVisible(el)) return false;
      const t = (el.textContent || "").trim();
      const r = el.getBoundingClientRect();
      return (
        (t === "登入" || t === "登录" || t === "註冊" || t === "注册" || t === "Log in" || t === "Sign in") &&
        r.width < 180
      );
    });
    if (hasLoginBtn) return false;
    // Qwen 實機特徵：已登入且輸入框為空時，必會顯示 #voice-input-button；未登入時會隱藏 .record-btn-container
    const inp = findInputElement();
    if (inp && !readInputText(inp) && !findSendButton()) return false;
    if (inp && (readInputText(inp) || findSendButton())) return null;
    return null;
  }

  function isMeaningful(txt) {
    return Boolean(txt && /[\u4e00-\u9fffA-Za-z0-9]/.test(txt));
  }

  function clearNoSpeechTimer() {
    if (noSpeechTimer) {
      clearTimeout(noSpeechTimer);
      noSpeechTimer = null;
    }
  }

  function pushResult(text, source = "qwen_input", roundId = currentRoundId) {
    const clean = (text || "").trim();
    if (!clean || !isMeaningful(clean)) return;
    if (source === "qwen_input" && roundId > 0 && roundId === resultSentForRound) return;
    resultSentForRound = roundId;
    clearNoSpeechTimer();
    setInterimStreaming(false);
    sendBg("BRIDGE_RESULT", { text: clean, source, site: SITE_ID, round_id: roundId, url: location.href });
    flashChip("已秒傳對話框 ✓");
  }

  function pushInterimIfChanged() {
    if (!voiceActive && !isRecordingUI()) return;
    const inp = findInputElement();
    const cur = readInputText(inp);
    if (!cur || cur === baselineInputText || cur === lastInterimSent) return;
    lastInterimSent = cur;
    sendBg("BRIDGE_INTERIM", { text: cur, site: SITE_ID, round_id: currentRoundId });
  }

  function setInterimStreaming(enabled) {
    if (interimPollTimer) {
      clearInterval(interimPollTimer);
      interimPollTimer = null;
    }
    if (enabled) {
      lastInterimSent = "";
      interimPollTimer = setInterval(() => {
        if (!voiceActive && !isRecordingUI()) {
          setInterimStreaming(false);
          return;
        }
        pushInterimIfChanged();
      }, INTERIM_POLL_MS);
    }
  }

  function armAutoGrab(enabled) {
    autoGrabArmed = Boolean(enabled);
    if (armedPollTimer) {
      clearInterval(armedPollTimer);
      armedPollTimer = null;
    }
    clearNoSpeechTimer();
    if (autoGrabArmed) {
      const armedRound = currentRoundId;
      noSpeechTimer = setTimeout(() => {
        noSpeechTimer = null;
        if (!autoGrabArmed || armedRound !== currentRoundId) return;
        if (resultSentForRound === armedRound) return;
        const inp = findInputElement();
        if (inp && inp.readOnly) return;
        const txt = readInputText(inp);
        if (!isMeaningful(txt) || txt === baselineInputText) {
          armAutoGrab(false);
          voiceActive = false;
          setInterimStreaming(false);
          sendBg("BRIDGE_ACK", {
            action: "no_speech",
            site: SITE_ID,
            round_id: armedRound,
            ok: true,
            found: false,
            message: "未偵測到語音",
          });
        }
      }, EMPTY_WAIT_MS);
      armedPollTimer = setInterval(() => {
        if (!autoGrabArmed) {
          clearInterval(armedPollTimer);
          armedPollTimer = null;
          return;
        }
        checkForCapturedText();
      }, ARMED_POLL_MS);
    }
  }

  function checkForCapturedText() {
    if (!autoGrabArmed) return;
    if (currentRoundId > 0 && resultSentForRound === currentRoundId) {
      armAutoGrab(false);
      return;
    }
    // 嚴格等待錄音 UI 關閉且輸入框解除 readonly 後才讀取最終文字
    if (isRecordingUI()) return;
    const inp = findInputElement();
    if (!inp || inp.readOnly) return;

    const inpText = readInputText(inp);
    if (!isMeaningful(inpText) || inpText === baselineInputText) return;

    if (inpText !== lastObservedText || captureTimer === null) {
      clearNoSpeechTimer();
      lastObservedText = inpText;
      const capRound = currentRoundId;
      clearTimeout(captureTimer);
      captureTimer = setTimeout(() => {
        captureTimer = null;
        if (capRound !== currentRoundId || !autoGrabArmed) return;
        if (isRecordingUI()) return;
        const curInp = findInputElement();
        if (!curInp || curInp.readOnly) return;
        const finalTxt = readInputText(curInp);
        if (isMeaningful(finalTxt) && finalTxt !== baselineInputText) {
          armAutoGrab(false);
          voiceActive = false;
          pushResult(finalTxt, "qwen_input", capRound);
          clearInputElement(curInp);
        }
      }, DEBOUNCE_MS);
    }
  }

  async function ensureMicReady(maxWaitMs = 900) {
    let clearedSend = false;
    if (findSendButton() && !findMicButton()) {
      const inp = findInputElement();
      if (inp) {
        clearedSend = true;
        clearInputElement(inp);
        const t0 = Date.now();
        while (Date.now() - t0 < maxWaitMs) {
          await sleep(60);
          if (findMicButton()) break;
        }
      }
    }
    return {
      cleared_send: clearedSend,
      micReady: Boolean(findMicButton()),
      still_send: Boolean(findSendButton()),
    };
  }

  const observer = new MutationObserver(() => {
    if (voiceActive || isRecordingUI()) pushInterimIfChanged();
    if (autoGrabArmed) checkForCapturedText();
  });
  observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });

  async function doStartVoice(cmd) {
    if (captureTimer) {
      clearTimeout(captureTimer);
      captureTimer = null;
    }
    const incomingRound = Number(cmd.payload?.round_id || 0);
    currentRoundId = incomingRound > 0 ? incomingRound : currentRoundId + 1;
    armAutoGrab(false);
    lastObservedText = "";
    lastError = "";

    if (isRecordingUI()) {
      voiceActive = true;
      setInterimStreaming(true);
      await sendBg("BRIDGE_ACK", {
        id: cmd.id,
        action: "start_voice",
        site: SITE_ID,
        round_id: currentRoundId,
        ok: true,
        voice_active: true,
        recording_ui: true,
      });
      return;
    }

    const readyInfo = await ensureMicReady(900);
    const inp = findInputElement();
    baselineInputText = readInputText(inp);

    let micBtn = findMicButton();
    if (!micBtn) {
      for (let i = 0; i < 4; i++) {
        await sleep(120);
        if (isRecordingUI()) {
          voiceActive = true;
          setInterimStreaming(true);
          await sendBg("BRIDGE_ACK", {
            id: cmd.id,
            action: "start_voice",
            site: SITE_ID,
            round_id: currentRoundId,
            ok: true,
            voice_active: true,
            recording_ui: true,
          });
          return;
        }
        micBtn = findMicButton();
        if (micBtn) break;
      }
    }

    if (!micBtn) {
      const logged = detectLoggedIn();
      lastError =
        logged === false
          ? "通義千問尚未登入（未登入不顯示語音輸入鍵）"
          : readyInfo.still_send
          ? "輸入框仍有文字（傳送鍵遮蔽麥克風）"
          : "找不到 Qwen 語音輸入按鈕 (#voice-input-button)";
      await sendBg("BRIDGE_ACK", {
        id: cmd.id,
        action: "start_voice",
        site: SITE_ID,
        round_id: currentRoundId,
        ok: false,
        voice_active: false,
        message: lastError,
      });
      return;
    }

    highlightElement(micBtn, "#ff6b7d");
    triggerClick(micBtn);
    voiceActive = true;
    setInterimStreaming(true);

    let appeared = false;
    for (let i = 0; i < 10; i++) {
      await sleep(60);
      if (isRecordingUI()) {
        appeared = true;
        break;
      }
    }

    await sendBg("BRIDGE_ACK", {
      id: cmd.id,
      action: "start_voice",
      site: SITE_ID,
      round_id: currentRoundId,
      ok: true,
      voice_active: true,
      recording_ui: appeared,
      target: describeEl(micBtn),
    });
  }

  async function doStopVoice(cmd) {
    let confirmBtn = findConfirmButton();
    if (!confirmBtn) {
      for (let i = 0; i < 8; i++) {
        await sleep(50);
        confirmBtn = findConfirmButton();
        if (confirmBtn) break;
      }
    }

    if (!confirmBtn) {
      // 可能已經自動結束錄音並把文字放進輸入框
      if (!isRecordingUI()) {
        voiceActive = false;
        armAutoGrab(true);
        await sendBg("BRIDGE_ACK", {
          id: cmd.id,
          action: "stop_voice",
          site: SITE_ID,
          round_id: currentRoundId,
          ok: true,
          voice_active: false,
          recording_ui: false,
          method: "already_stopped",
        });
        checkForCapturedText();
        return;
      }
      lastError = "找不到 Qwen 確認按鈕 (button.button-confirm)";
      await sendBg("BRIDGE_ACK", {
        id: cmd.id,
        action: "stop_voice",
        site: SITE_ID,
        round_id: currentRoundId,
        ok: false,
        voice_active: true,
        recording_ui: true,
        message: lastError,
      });
      return;
    }

    highlightElement(confirmBtn, "#6ccb5f");
    triggerClick(confirmBtn);
    let method = "confirm_btn";

    let stillActive = isRecordingUI();
    if (stillActive) {
      for (let i = 0; i < 15; i++) {
        await sleep(60);
        if (!isRecordingUI()) {
          stillActive = false;
          break;
        }
      }
      if (stillActive) {
        const retry = findConfirmButton();
        if (retry) triggerClick(retry);
        await sleep(200);
        stillActive = isRecordingUI();
        method += "+retry";
      }
    }

    voiceActive = stillActive;
    if (!stillActive) setInterimStreaming(false);
    lastError = stillActive ? "Qwen 錄音尚未關閉" : "";
    await sendBg("BRIDGE_ACK", {
      id: cmd.id,
      action: "stop_voice",
      site: SITE_ID,
      round_id: currentRoundId,
      ok: true,
      voice_active: stillActive,
      recording_ui: stillActive,
      method,
      target: describeEl(confirmBtn),
      message: lastError,
    });

    if (!stillActive) {
      armAutoGrab(true);
      checkForCapturedText();
    }
  }

  async function doCancelVoice(cmd) {
    setInterimStreaming(false);
    armAutoGrab(false);
    voiceActive = false;
    clearTimeout(captureTimer);
    captureTimer = null;
    const cancelBtn = findCancelButton();
    if (cancelBtn) {
      highlightElement(cancelBtn, "#ff99a4");
      triggerClick(cancelBtn);
      await sendBg("BRIDGE_ACK", {
        id: cmd.id,
        action: "cancel_voice",
        site: SITE_ID,
        round_id: currentRoundId,
        ok: true,
        voice_active: false,
        target: describeEl(cancelBtn),
      });
      return;
    }
    await sendBg("BRIDGE_ACK", {
      id: cmd.id,
      action: "cancel_voice",
      site: SITE_ID,
      round_id: currentRoundId,
      ok: true,
      voice_active: false,
    });
  }

  async function handleCommand(cmd) {
    if (!cmd || !cmd.type) return;
    if (cmd.type === "start_voice") await doStartVoice(cmd);
    else if (cmd.type === "stop_voice") await doStopVoice(cmd);
    else if (cmd.type === "cancel_voice") await doCancelVoice(cmd);
    else if (cmd.type === "toggle_voice") {
      if (voiceActive || isRecordingUI()) await doStopVoice(cmd);
      else await doStartVoice(cmd);
    } else if (cmd.type === "grab_latest") {
      const inp = findInputElement();
      const inpText = readInputText(inp);
      if (isMeaningful(inpText)) {
        pushResult(inpText, "qwen_user_chip", currentRoundId);
        clearInputElement(inp);
        await sendBg("BRIDGE_ACK", { id: cmd.id, action: "grab_latest", site: SITE_ID, ok: true, found: true });
      } else {
        await sendBg("BRIDGE_ACK", { id: cmd.id, action: "grab_latest", site: SITE_ID, ok: false, found: false, message: "輸入框沒有語音文字" });
      }
    } else if (cmd.type === "diagnose") {
      const inp = findInputElement();
      await sendBg("BRIDGE_ACK", {
        id: cmd.id,
        action: "diagnose",
        site: SITE_ID,
        ok: true,
        logged_in: detectLoggedIn(),
        recording_ui: isRecordingUI(),
        input: describeEl(inp),
        input_readonly: Boolean(inp && inp.readOnly),
        input_text: readInputText(inp).slice(0, 60),
        mic: describeEl(findMicButton()),
        send_btn: describeEl(findSendButton()),
        confirm_btn: describeEl(findConfirmButton()),
        cancel_btn: describeEl(findCancelButton()),
      });
    }
  }

  const processedCmdIds = new Set();
  function enqueueCommands(commands) {
    if (!Array.isArray(commands)) return;
    for (const cmd of commands) {
      if (cmd && cmd.id) {
        if (processedCmdIds.has(cmd.id)) continue;
        processedCmdIds.add(cmd.id);
        if (processedCmdIds.size > 120) {
          const first = processedCmdIds.values().next().value;
          processedCmdIds.delete(first);
        }
      }
      cmdChain = cmdChain.then(() => handleCommand(cmd)).catch((e) => console.error("[LiaoTian Qwen]", e));
    }
  }

  let chipEl = null;
  function ensureHelperChip() {
    if (chipEl || !document.body) return;
    chipEl = document.createElement("button");
    chipEl.id = "liaotian-voice-chip";
    chipEl.textContent = "↗ 擷取千問文字";
    Object.assign(chipEl.style, {
      position: "fixed",
      right: "18px",
      bottom: "92px",
      zIndex: "2147483640",
      padding: "6px 12px",
      borderRadius: "999px",
      border: "1px solid rgba(120,120,140,0.35)",
      background: "rgba(28, 28, 34, 0.88)",
      color: "#FFFFFF",
      fontSize: "12px",
      cursor: "pointer",
      backdropFilter: "blur(8px)",
    });
    chipEl.addEventListener("click", () => {
      const inp = findInputElement();
      const inpText = readInputText(inp);
      if (isMeaningful(inpText)) {
        pushResult(inpText, "qwen_user_chip", currentRoundId);
        clearInputElement(inp);
      } else {
        flashChip("找不到文字");
      }
    });
    document.body.appendChild(chipEl);
  }

  function flashChip(label) {
    if (!chipEl) return;
    chipEl.textContent = label;
    setTimeout(() => { if (chipEl) chipEl.textContent = "↗ 擷取千問文字"; }, 1400);
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg) return false;
    if (msg.type === "EXT_PING") {
      const recActive = isRecordingUI();
      sendResponse({
        ok: true,
        payload: {
          site: SITE_ID,
          ext_alive: true,
          tab_open: true,
          content_ready: true,
          logged_in: detectLoggedIn(),
          url: location.href,
          title: document.title,
          voice_active: voiceActive || recActive,
          recording_ui: recActive,
          version: EXT_VERSION,
          last_error: lastError,
        },
      });
      return true;
    }
    if (msg.type === "EXT_EXEC_COMMAND" && msg.command) {
      enqueueCommands([msg.command]);
      sendResponse({ ok: true });
      return true;
    }
    if (msg.type === "POPUP_GRAB_LATEST") {
      const inp = findInputElement();
      const txt = readInputText(inp);
      if (isMeaningful(txt)) {
        pushResult(txt, "qwen_popup", currentRoundId);
        clearInputElement(inp);
        sendResponse({ ok: true, length: txt.length, preview: txt.slice(0, 28) });
      } else {
        sendResponse({ ok: false, error: "輸入框沒有語音文字" });
      }
      return true;
    }
    if (msg.type === "POPUP_TEST_MIC") {
      const mic = findMicButton();
      if (mic) highlightElement(mic, "#00a8ff");
      const confirm = findConfirmButton();
      if (confirm) highlightElement(confirm, "#6ccb5f");
      sendResponse({
        ok: Boolean(mic || confirm),
        mic: mic ? `千問麥克風(藍框) ${describeEl(mic)}` : (confirm ? `千問確認鍵(綠框) ${describeEl(confirm)}` : "未找到麥克風（請確認已登入且輸入框為空）"),
        user_msg: readInputText(findInputElement()).slice(0, 20),
      });
      return true;
    }
    return false;
  });

  async function pollLoop() {
    while (true) {
      const resp = await sendBg("BRIDGE_POLL", { site: SITE_ID, wait_ms: 1500 });
      if (resp && resp.ok && resp.data && Array.isArray(resp.data.commands)) {
        enqueueCommands(resp.data.commands);
      } else {
        await sleep(800);
      }
    }
  }

  async function heartbeatLoop() {
    ensureHelperChip();
    const recActive = isRecordingUI();
    const resp = await sendBg("BRIDGE_HEARTBEAT", {
      site: SITE_ID,
      ext_alive: true,
      tab_open: true,
      content_ready: true,
      logged_in: detectLoggedIn(),
      url: location.href,
      title: document.title,
      voice_active: voiceActive || recActive,
      recording_ui: recActive,
      version: EXT_VERSION,
      last_error: lastError,
    });
    if (resp && resp.ok && resp.data && Array.isArray(resp.data.commands)) {
      enqueueCommands(resp.data.commands);
    }
  }

  window.__liaotianQwenTest = {
    findInputElement,
    findMicButton,
    findSendButton,
    findConfirmButton,
    findCancelButton,
    isRecordingUI,
    detectLoggedIn,
    clearInputElement,
    handleCommand,
  };

  heartbeatLoop();
  setInterval(heartbeatLoop, HEARTBEAT_MS);
  pollLoop();
})();
