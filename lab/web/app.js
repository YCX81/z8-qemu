// SPDX-License-Identifier: GPL-2.0-or-later
const $ = (id) => document.getElementById(id);

let lastHalfHeld = true;
let firmwaresLoaded = false;

async function postJson(url, body = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const txt = await res.text();
    console.warn("POST failed:", url, res.status, txt);
  }
  return res.ok;
}

function flashBtn(el) {
  if (!el) return;
  el.classList.add("pressed");
  setTimeout(() => el.classList.remove("pressed"), 140);
}

// Button click bindings
for (const btn of document.querySelectorAll("[data-key]")) {
  btn.addEventListener("click", () => {
    flashBtn(btn);
    postJson("/api/key", { key: btn.dataset.key });
  });
}

$("btn-half-toggle").addEventListener("click", () => {
  postJson("/api/half", { down: !lastHalfHeld });
});

$("btn-shutter").addEventListener("click", () => {
  flashBtn($("btn-shutter"));
  postJson("/api/shutter");
});

$("btn-release").addEventListener("click", () => {
  flashBtn($("btn-release"));
  postJson("/api/half", { down: false });
});

$("btn-mode-photo").addEventListener("click", () => postJson("/api/mode", { mode: "photo" }));
$("btn-mode-movie").addEventListener("click", () => postJson("/api/mode", { mode: "movie" }));

for (const btn of document.querySelectorAll("[data-lang]")) {
  btn.addEventListener("click", () => postJson("/api/lang", { lang: btn.dataset.lang }));
}

for (const btn of document.querySelectorAll("[data-ev]")) {
  btn.addEventListener("click", () => postJson("/api/power/event", { ev: Number(btn.dataset.ev) }));
}

$("btn-card-pull").addEventListener("click", () => postJson("/api/card/hotplug", { present: false }));
$("btn-card-insert").addEventListener("click", () => postJson("/api/card/hotplug", { present: true }));
$("btn-exp-minus").addEventListener("click", () => postJson("/api/exposure-mode", { delta: -1 }));
$("btn-exp-plus").addEventListener("click", () => postJson("/api/exposure-mode", { delta: 1 }));

// Unified QEMU 11.1.1 EXPEED 7 Peripherals & Dynamic Bayer bindings
for (const btn of document.querySelectorAll("[data-bayer]")) {
  btn.addEventListener("click", async () => {
    flashBtn(btn);
    const scene = btn.dataset.bayer;
    $("bayer-msg").textContent = `正在向传感器注入场景: ${scene}...`;
    const ok = await postJson("/api/bayer/scene", { scene });
    if (ok) {
      document.querySelectorAll(".bayer-chip").forEach((c) => c.classList.toggle("active", c === btn));
      $("bayer-msg").textContent = `已实时切换传感器图源 → ${scene}（约 1 秒内刷新取景画面）`;
    } else {
      $("bayer-msg").textContent = "切换失败，请查看日志";
    }
  });
}

$("btn-upload-bayer").addEventListener("click", async () => {
  const inp = $("inp-bayer-file");
  if (!inp.files || !inp.files.length) {
    $("bayer-msg").textContent = "请先选择一张 PNG / JPG / WebP 图片";
    return;
  }
  const file = inp.files[0];
  $("bayer-msg").textContent = `正在转换 ${file.name} 为 12-bit 线性 RGGB...`;
  const buf = await file.arrayBuffer();
  const res = await fetch("/api/bayer/upload?name=" + encodeURIComponent(file.name), {
    method: "POST",
    body: buf,
  });
  const data = await res.json();
  if (res.ok) {
    document.querySelectorAll(".bayer-chip").forEach((c) => c.classList.remove("active"));
    $("bayer-msg").textContent = `已直灌传感器: ${file.name} (${data.width}×${data.height} RGGB, #${data.frame_id})`;
  } else {
    $("bayer-msg").textContent = "注入失败: " + (data.error || res.status);
  }
});

$("btn-eye-lcd").addEventListener("click", () => postJson("/api/eye", { evf: false }));
$("btn-eye-evf").addEventListener("click", () => postJson("/api/eye", { evf: true }));

$("btn-lens-mount").addEventListener("click", () => postJson("/api/lens", { mounted: true }));
$("btn-lens-unmount").addEventListener("click", () => postJson("/api/lens", { mounted: false }));
for (const btn of document.querySelectorAll("[data-focal]")) {
  btn.addEventListener("click", () => {
    const mm = Number(btn.dataset.focal);
    $("rng-focal").value = String(mm);
    $("lbl-focal").textContent = `${mm} mm`;
    postJson("/api/lens", { focal_mm: mm });
  });
}
$("rng-focal").addEventListener("input", (e) => {
  $("lbl-focal").textContent = `${e.target.value} mm`;
});
$("rng-focal").addEventListener("change", (e) => {
  postJson("/api/lens", { focal_mm: Number(e.target.value) });
});

for (const btn of document.querySelectorAll("[data-imu-mg]")) {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".imu-chip").forEach((c) => c.classList.toggle("active", c === btn));
    postJson("/api/imu", { mg: btn.dataset.imuMg, dps: btn.dataset.imuDps });
  });
}

$("btn-usb-plug").addEventListener("click", () => postJson("/api/usb", { cable: true }));
$("btn-usb-unplug").addEventListener("click", () => postJson("/api/usb", { cable: false }));

$("btn-stop").addEventListener("click", () => {
  if (confirm("确定停止当前 QEMU 实例吗？（稍后可在“固件与虚拟卡”里随时重启）")) {
    postJson("/api/stop");
  }
});

// Keyboard shortcuts (ignored when typing in inputs/selects)
const KEY_MAP = {
  ArrowUp: "up",
  KeyW: "up",
  ArrowDown: "down",
  KeyS: "down",
  ArrowLeft: "left",
  KeyA: "left",
  ArrowRight: "right",
  KeyD: "right",
  Enter: "ok",
  KeyM: "menu",
  KeyP: "playback",
  KeyI: "j",
  KeyV: "rec",
};

document.addEventListener("keydown", (e) => {
  const tag = (e.target && e.target.tagName) || "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;

  if (KEY_MAP[e.code]) {
    e.preventDefault();
    const k = KEY_MAP[e.code];
    flashBtn(document.querySelector(`[data-key="${k}"]`));
    postJson("/api/key", { key: k });
  } else if (e.code === "Space") {
    e.preventDefault();
    flashBtn($("btn-shutter"));
    postJson("/api/shutter");
  } else if (e.code === "KeyH") {
    e.preventDefault();
    postJson("/api/half", { down: !lastHalfHeld });
  } else if (e.code === "KeyR") {
    e.preventDefault();
    flashBtn($("btn-release"));
    postJson("/api/half", { down: false });
  }
});

// Tabs
for (const tab of document.querySelectorAll(".tab")) {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    tab.classList.add("active");
    $("tab-" + tab.dataset.tab).classList.add("active");
    if (tab.dataset.tab === "card") refreshCardFiles();
  });
}

// Reboot buttons (serialized to prevent duplicate clicks)
let rebootBusy = false;
async function doReboot(reuseCard) {
  if (rebootBusy) return;
  rebootBusy = true;
  $("btn-reboot-keep").disabled = true;
  $("btn-reboot-fresh").disabled = true;
  try {
    const customPath = $("inp-firmware").value.trim();
    const main = customPath || $("sel-firmware").value;
    const cardMode = $("sel-card-mode").value;
    $("boot-overlay").classList.remove("hidden");
    $("boot-text").textContent = reuseCard ? "正在冷重启（保留虚拟卡）..." : "正在重建虚拟卡并启动...";
    await postJson("/api/reboot", { main, card_mode: cardMode, reuse_card: reuseCard });
  } finally {
    setTimeout(() => {
      rebootBusy = false;
      $("btn-reboot-keep").disabled = false;
      $("btn-reboot-fresh").disabled = false;
    }, 2000);
  }
}

// Attach infinite MJPEG stream after page load so browser tab & automation load events complete immediately
window.addEventListener("load", () => {
  setTimeout(() => {
    const img = $("lcd-stream");
    if (img && !img.getAttribute("src")) {
      img.src = "/stream";
    }
  }, 50);
});

// Reconnect MJPEG stream only if the browser drops it
$("lcd-stream").addEventListener("error", () => {
  setTimeout(() => {
    $("lcd-stream").src = "/stream?t=" + Date.now();
  }, 1000);
});

$("btn-reboot-keep").addEventListener("click", () => doReboot(true));
$("btn-reboot-fresh").addEventListener("click", () => doReboot(false));

// Upload custom .cube LUT
$("btn-upload-lut").addEventListener("click", async () => {
  const inp = $("inp-lut-file");
  if (!inp.files || !inp.files.length) {
    $("upload-msg").textContent = "请先选择一个 .cube 文件";
    return;
  }
  const file = inp.files[0];
  const buf = await file.arrayBuffer();
  const res = await fetch("/api/card/upload-lut?name=" + encodeURIComponent(file.name), {
    method: "POST",
    body: buf,
  });
  const data = await res.json();
  if (res.ok) {
    $("upload-msg").textContent = `已暂存 ${data.path} (${data.bytes} B)，点击“冷重启（保留卡）”即可生效。`;
  } else {
    $("upload-msg").textContent = "上传失败: " + (data.error || res.status);
  }
});

// Virtual Card File Browser
function fmtSize(n) {
  if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(2) + " MB";
  if (n >= 1024) return (n / 1024).toFixed(1) + " KB";
  return n + " B";
}

async function refreshCardFiles() {
  const box = $("card-file-list");
  try {
    const res = await fetch("/api/card/files");
    const data = await res.json();
    const files = (data.files || []).filter((f) => !f.directory);
    if (!files.length) {
      box.textContent = "（虚拟卡目前为空）";
      return;
    }
    box.innerHTML = files
      .map(
        (f) => `<div class="file-row">
          <a href="/api/card/download?path=${encodeURIComponent(f.path)}" download>${f.path}</a>
          <span class="file-size">${fmtSize(f.size)}</span>
        </div>`
      )
      .join("");
  } catch (e) {
    box.textContent = "读取虚拟卡失败: " + e;
  }
}
$("btn-refresh-card").addEventListener("click", refreshCardFiles);

function renderKV(containerId, rows) {
  const el = $(containerId);
  if (!rows.length) {
    el.innerHTML = `<div class="kv-item" style="grid-column:1/-1"><span class="kv-k">未检测到该模块（原厂固件或未初始化）</span></div>`;
    return;
  }
  el.innerHTML = rows
    .map(([k, v, cls]) => `<div class="kv-item"><span class="kv-k">${k}</span><span class="kv-v ${cls || ""}">${v}</span></div>`)
    .join("");
}

function setSafety(id, label, count) {
  const el = $(id);
  el.textContent = `${label} ${count}`;
  el.className = "safety " + (count ? "bad" : "ok");
}

async function pollStatus() {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), 4000);
  try {
    const res = await fetch("/api/status", { signal: ac.signal });
    const s = await res.json();

    $("fw-subtitle").textContent = `${s.main} · 卡模式: ${s.card_mode} · 会话 #${s.session_num}`;

    const pill = $("phase-pill");
    pill.textContent = s.phase || "运行中";
    pill.className = "pill " + (s.error ? "pill-err" : s.ready ? "pill-ok" : "pill-boot");

    if (s.qemu_version) {
      $("qemu-ver-pill").textContent = `QEMU ${s.qemu_version}`;
    }

    const hub = s.hub || {};
    $("stream-pill").textContent = `${hub.zero_stop === false ? "QMP" : "SHM"} ${hub.stream_fps || 0} fps`;

    $("m-vt").textContent = `${(s.virtual_s || 0).toFixed(1)}s`;
    $("m-speed").textContent = `×${(s.speed_ratio || 0).toFixed(2)}`;
    $("m-lcd").textContent = String(hub.lcd_frames || s.lcd_frames || 0);
    $("m-raw").textContent = String(s.raw_frames || 0);

    const diag = s.diag || {};
    setSafety("b-z8unk", "Z8_UNK", s.z8_unk || 0);
    setSafety("b-z9unk", "Z9_UNK", s.z9_unk || 0);
    setSafety("b-panic", "PANIC", s.panics || 0);
    setSafety("b-err", "ERR", diag.err_nz ? 1 : 0);

    // Boot overlay hide once first frame is streaming
    if (s.ready || (hub.lcd_frames || 0) > 0) {
      $("boot-overlay").classList.add("hidden");
    } else {
      $("boot-overlay").classList.remove("hidden");
      $("boot-text").textContent = s.phase || "正在启动...";
    }

    // Latched states
    lastHalfHeld = !!s.half_held;
    $("btn-half-toggle").classList.toggle("latched", lastHalfHeld);
    $("btn-mode-photo").classList.toggle("active", !s.movie_mode);
    $("btn-mode-movie").classList.toggle("active", !!s.movie_mode);

    const menu = diag.menu || {};
    $("menu-crumb").textContent = menu.page_name
      ? `${menu.page_name} (${menu.page_hex || "0x0"}) · 选中 ${menu.selected || 0}/${menu.count || 0}`
      : s.phase;

    // Diagnostics cards
    renderKV("diag-general", [
      ["Build ID", diag.build_id || "—"],
      ["界面语言", diag.lang_label || s.lang || "—"],
      ["当前页面", menu.page_hex || "0x0"],
      ["选中项", `${menu.selected || 0} / ${menu.count || 0}`],
      ["卡槽状态", s.card_present ? "已插入" : "已拔出", s.card_present ? "on" : "warn"],
      ["墙钟耗时", `${(s.wall_s || 0).toFixed(0)}s`],
    ]);

    const nf = diag.nofenestra;
    renderKV(
      "diag-nf",
      nf
        ? [
            ["boot_phase", nf.boot_phase, nf.boot_phase === 2 ? "on" : "warn"],
            ["safe_bypass", `${nf.safe_bypass} (r=${nf.bypass_reason})`, nf.safe_bypass ? "warn" : "on"],
            ["enabled_mask", nf.enabled_mask, "on"],
            ["C64 槽位上限", nf.c64_limit, nf.c64_limit === 64 ? "on" : ""],
            ["竖屏录像门控", nf.portrait_gate ? "ON" : "OFF", nf.portrait_gate ? "on" : ""],
            ["息屏 quiesce", nf.standby_quiesce, nf.standby_quiesce ? "warn" : "on"],
            ["CFG 保存", `ok=${nf.cfg_saves_ok} err=${nf.cfg_saves_err}`, nf.cfg_saves_err ? "bad" : "on"],
          ]
        : []
    );

    const v7 = diag.v71r7;
    renderKV(
      "diag-lut",
      v7
        ? [
            ["LUT 生效", v7.lut_active ? "ACTIVE" : "OFF", v7.lut_active ? "on" : ""],
            ["视频池挂起", v7.pool_suspended ? "SUSPENDED" : "NO", v7.pool_suspended ? "warn" : ""],
            ["Layer0 显存", v7.layer0_bytes ? fmtSize(v7.layer0_bytes) : "0 B"],
            ["Layer0 调色帧", v7.layer0_grades || 0, (v7.layer0_grades || 0) > 0 ? "on" : ""],
            ["显示替换帧", v7.layer0_disp_sub || 0],
            ["Anchor Gen", v7.gen || 0],
          ]
        : []
    );

    const lp = diag.live_photo;
    const mic = s.mic || {};
    renderKV(
      "diag-live",
      lp
        ? [
            ["实况开关", lp.requested ? "ON" : "OFF", lp.requested ? "on" : ""],
            [
              "◎ LIVE 徽标",
              lp.badge_label || lp.display_status_hex || "—",
              lp.live_ready ? "on" : lp.live_busy ? "warn" : lp.display_status === 0xffffffff ? "" : "warn",
            ],
            [
              "虚拟麦克风",
              mic.enabled
                ? mic.rx_enabled
                  ? `RX 活跃 (${mic.blocks_sent || 0} 块)`
                  : `就绪 (${mic.blocks_sent || 0} 块)`
                : "关闭",
              mic.rx_enabled ? "on" : "",
            ],
            [
              "音频预热",
              lp.audio_error
                ? `ERR ${lp.audio_error}`
                : lp.audio_active
                  ? lp.audio_warm
                    ? "预热中"
                    : "已就绪 (48kHz)"
                  : "待机",
              lp.audio_error ? "bad" : lp.audio_active && !lp.audio_warm ? "on" : lp.audio_warm ? "warn" : "",
            ],
            ["HEVC 编码帧", lp.stream_encoded || 0, (lp.stream_encoded || 0) > 0 ? "on" : ""],
            [
              "实况成片",
              `tx=${lp.tx_count || 0} err=${lp.tx_err || 0}`,
              lp.tx_err ? "bad" : (lp.tx_count || 0) > 0 ? "on" : "",
            ],
            ["快门 / 写入", `press=${lp.full_presses || 0} wr=${lp.writer_returns || 0}`],
            ["徽标渲染", `ok=${lp.icon_presents || 0} fail=${lp.icon_present_fail || 0}`, lp.icon_present_fail ? "warn" : (lp.icon_presents || 0) > 0 ? "on" : ""],
            ["Standby Pause", lp.standby_pause, lp.standby_pause ? "warn" : "on"],
          ]
        : []
    );

    const pb = diag.playback;
    const pbStageNames = { 0: "待机", 2: "原生播放中", 3: "返回照片页" };
    renderKV(
      "diag-pb",
      pb
        ? [
            ["回放服务", pb.started ? "已启动" : "未启动", pb.started ? "on" : ""],
            [
              "当前实况配对",
              pb.cache_valid ? `有效 (${pb.nb_w}×${pb.nb_h})` : pb.lookup_error ? `无配对 (e=${pb.lookup_error})` : "无",
              pb.cache_valid ? "on" : "",
            ],
            ["当前路径", pb.native_path || "—"],
            [
              "回放 LIVE 徽标",
              pb.badge_attached ? `已显示 (${pb.ui_presented || 0})` : `未附着 (${pb.ui_presented || 0})`,
              pb.badge_attached ? "on" : pb.ui_render_error ? "bad" : "",
            ],
            [
              "REC 播放",
              `starts=${pb.nb_starts || 0} ret=${pb.nb_returns || 0}`,
              (pb.nb_starts || 0) > 0 ? "on" : pb.nb_fail ? "bad" : "",
            ],
            ["播放器状态", pbStageNames[pb.nb_stage] || String(pb.nb_stage || 0), pb.nb_stage === 2 ? "on" : ""],
          ]
        : []
    );

    // Unified QEMU 11.1.1 EXPEED 7 Subsystems telemetry
    const sub = s.subsystems || {};
    const by = sub.bayer;
    renderKV(
      "periph-bayer",
      by
        ? [
            ["当前场景", sub.bayer_scene || "default", sub.bayer_scene && sub.bayer_scene !== "default" ? "on" : ""],
            ["传感器尺寸", `${by.width || 0}×${by.height || 0}`],
            ["SHM 热重载", by.shm_reloads || 0, (by.shm_reloads || 0) > 0 ? "on" : ""],
            ["文件热重载", by.file_reloads || 0],
          ]
        : []
    );

    const eye = sub.eye;
    const lens = sub.lens;
    if (eye) {
      const evfNear = eye.level === 0;
      $("btn-eye-evf").classList.toggle("active", evfNear);
      $("btn-eye-lcd").classList.toggle("active", !evfNear);
    }
    if (lens) {
      $("btn-lens-mount").classList.toggle("active", !!lens.mounted);
      $("btn-lens-unmount").classList.toggle("active", !lens.mounted);
    }
    const eyeLensRows = [];
    if (eye) {
      eyeLensRows.push(
        ["眼控模式", eye.level === 0 ? "EVF (贴眼)" : "背屏 LCD (远离)", eye.level === 0 ? "warn" : "on"],
        ["眼控边沿/I2C", `edge=${eye.edges || 0} wr=${eye.peer_writes || 0}`]
      );
    }
    if (lens) {
      eyeLensRows.push(
        ["镜头状态", lens.mounted ? `${lens.name || "Z-Lens"}` : "未安装", lens.mounted ? "on" : "warn"],
        ["焦距 / 编码", `${lens.focal_mm || 0} mm (code=${lens.focal_code || 0})`]
      );
    }
    if (typeof sub.audio_wav_bytes === "number") {
      eyeLensRows.push(["音频 WAV", sub.audio_wav_bytes > 44 ? fmtSize(sub.audio_wav_bytes) : "待机 (0 B)"]);
    }
    renderKV("periph-eye-lens", eyeLensRows);

    const imu = sub.imu;
    renderKV(
      "periph-imu",
      imu
        ? [
            ["加速度 (mg)", (imu.mg || [0, 0, 0]).join(" : ")],
            ["角速度模式", imu.dps_mode === "sine" ? "sine (微抖)" : (imu.mdps || [0, 0, 0]).join(" : ")],
            ["FIFO 包数", `${imu.fifo_packets || 0} (len=${imu.fifo_len || 0})`],
            ["I2C 读写", `R=${imu.reads || 0} W=${imu.writes || 0}`],
          ]
        : []
    );

    const usb = sub.usb;
    if (usb) {
      $("btn-usb-plug").classList.toggle("active", !!usb.cable);
      $("btn-usb-unplug").classList.toggle("active", !usb.cable);
    }
    if (sub.usbip_socket) {
      $("usbip-cmd").textContent = `python3 z8_ptp_client.py unix:${sub.usbip_socket} info`;
    }
    const usbRows = [];
    if (usb) {
      usbRows.push(
        ["USB-C 数据线", usb.cable ? "已连接 (VBUS=1)" : "未连接", usb.cable ? "on" : ""],
        ["USB 枚举/VID", usb.enumerated ? `${usb.vid}:${usb.pid}` : `ready=${usb.ready ? "Y" : "N"}`]
      );
    }
    renderKV("periph-usb-ai", usbRows);

    // Populate firmware dropdown once
    if (!firmwaresLoaded && Array.isArray(s.known_firmwares) && s.known_firmwares.length) {
      const sel = $("sel-firmware");
      sel.innerHTML = s.known_firmwares
        .map((f) => `<option value="${f.path}">${f.label} (${f.mtime})</option>`)
        .join("");
      sel.value = s.main;
      $("sel-card-mode").value = s.card_mode;
      firmwaresLoaded = true;
    }

    // Event log & stderr tail
    if (Array.isArray(s.events)) {
      $("event-log").innerHTML = s.events
        .slice()
        .reverse()
        .map((ev) => `<div class="ev-line"><span class="ev-ts">${ev.ts}</span><span class="ev-kind">[${ev.kind}]</span>${ev.msg}</div>`)
        .join("");
    }
    if (Array.isArray(s.stderr_tail)) {
      $("stderr-log").textContent = s.stderr_tail.join("\n");
    }
  } catch (err) {
    $("phase-pill").textContent = "连接已断开";
    $("phase-pill").className = "pill pill-err";
  } finally {
    clearTimeout(timer);
  }
  setTimeout(pollStatus, 700);
}

pollStatus();
