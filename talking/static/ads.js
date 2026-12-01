/* Free/trial ad break player. Resume only after the server confirms. */
(function (root) {
  let state = { break: null, tick: 0, playing: false };

  function $(id) { return document.getElementById(id); }

  function ensure() {
    let el = $("adBreak");
    if (el) return el;
    el = document.createElement("div");
    el.id = "adBreak";
    el.className = "ad-break";
    el.hidden = true;
    el.innerHTML = '<div class="ad-card">' +
      '<canvas id="adCanvas" width="640" height="360" class="ad-canvas"></canvas>' +
      '<video id="adVideo" class="ad-video" hidden playsinline></video>' +
      '<p id="adTitle" class="ad-title"></p>' +
      '<p id="adClock" class="ad-clock"></p>' +
      '<button type="button" id="adSkip" class="ad-skip" disabled>Пропустить</button>' +
      "</div>";
    document.body.appendChild(el);
    $("adSkip").addEventListener("click", skip);
    return el;
  }

  function paint(spot, elapsed) {
    const c = $("adCanvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    ctx.fillStyle = spot.bg || "#2ad4c6";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#041018";
    ctx.font = "28px system-ui";
    ctx.fillText(spot.title_ru || spot.title_en || "Ad", 24, 64);
    const left = Math.max(0, Math.ceil((spot.duration_s || 30) - elapsed));
    ctx.fillText(left + "s", 24, 120);
  }

  function show(br) {
    ensure();
    state.break = br;
    state.playing = true;
    $("adBreak").hidden = false;
    playSpot();
  }

  function hide() {
    state.playing = false;
    clearInterval(state.tick);
    const el = $("adBreak");
    if (el) el.hidden = true;
  }

  function currentSpot() {
    const br = state.break || {};
    return br.spot || (br.spots || [])[br.index || 0];
  }

  function playSpot() {
    const spot = currentSpot();
    if (!spot) return;
    const start = Date.now();
    $("adTitle").textContent = spot.title_ru || spot.title_en || "";
    $("adSkip").disabled = true;
    const video = $("adVideo");
    const canvas = $("adCanvas");
    if (spot.video) {
      canvas.hidden = true;
      video.hidden = false;
      video.src = spot.video;
      video.play().catch(function () { /* placeholder */ });
    } else {
      video.hidden = true;
      canvas.hidden = false;
    }
    clearInterval(state.tick);
    state.tick = setInterval(function () {
      const elapsed = (Date.now() - start) / 1000;
      $("adClock").textContent = Math.min(spot.duration_s || 30, elapsed).toFixed(0) + " / " + (spot.duration_s || 30);
      $("adSkip").disabled = elapsed < (spot.skip_after_s || 15);
      if (!spot.video) paint(spot, elapsed);
      if (elapsed >= (spot.duration_s || 30)) {
        clearInterval(state.tick);
        complete();
      }
    }, 200);
  }

  async function skip() {
    if (!state.break) return;
    const r = await fetch("/api/ads/break/skip", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ break_id: state.break.break_id }),
    });
    const body = await r.json().catch(function () { return {}; });
    if (!r.ok) return;
    afterAdvance(body);
  }

  async function complete() {
    if (!state.break) return;
    const r = await fetch("/api/ads/break/complete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ break_id: state.break.break_id }),
    });
    const body = await r.json().catch(function () { return {}; });
    if (!r.ok) return;
    afterAdvance(body);
  }

  async function afterAdvance(body) {
    state.break = body;
    if (body.done) {
      const conf = await fetch("/api/ads/break/resume", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ break_id: body.break_id }),
      });
      if (conf.ok) hide();
      return;
    }
    playSpot();
  }

  root.TalkingAds = { show, hide };
})(typeof globalThis !== "undefined" ? globalThis : this);
