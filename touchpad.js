// 触控板模式独立识别指针。纵向滚动复用专用模式的位移采样、灵敏度和衰减曲线。
const speed = $('speed'), fingers = new Map();
let track = false, gesture = null, tap = null, dragTimer = 0, heartbeat = 0, draw = 0;
function sendControl(message) {
  if (!online || !ws || ws.readyState !== 1) return;
  if (ws.bufferedAmount > 512 && message.startsWith('move ')) return;
  ws.send(message);
}
function saveSpeed(save = true) {
  $('speedValue').textContent = (speed.value / 10).toFixed(1) + '×';
  if (save) try { document.cookie = 'pointer3=' + speed.value + '; Max-Age=31536000; Path=/; SameSite=Strict'; } catch {}
}
try {
  const saved = document.cookie.match(/(?:^|;\s*)pointer3=(\d{1,2})(?:;|$)/);
  if (saved) speed.value = saved[1];
} catch {}
saveSpeed(false);
speed.onpointerdown = () => { clearTrack(); halt(); };
speed.oninput = () => saveSpeed(false);
speed.onchange = () => saveSpeed();
function releaseDrag() {
  clearTimeout(dragTimer);
  clearInterval(heartbeat);
  if (gesture?.kind === 'drag') sendControl('up');
}
function clearTrack() {
  releaseDrag();
  cancelAnimationFrame(draw);
  draw = 0;
  fingers.forEach(p => p.dot.remove());
  fingers.clear();
  gesture = tap = null;
}
function chooseMode(enabled) {
  clearTrack();
  track = enabled;
  halt();
  document.body.classList.toggle('track', track);
  $('trackMode').setAttribute('aria-pressed', String(track));
  $('scrollMode').setAttribute('aria-pressed', String(!track));
  pad.setAttribute('aria-label', track ? '多指触控区' : '单指滚动区');
  sendControl(track ? 'pad' : 'scroll');
}
$('scrollMode').onclick = () => chooseMode(false);
$('trackMode').onclick = () => chooseMode(true);
$('how').onclick = () => { clearTrack(); halt(); $('readme').showModal(); };
$('dismiss').onclick = () => $('readme').close();
for (const btn of $('tools').querySelectorAll('button')) {
  btn.onclick = () => {
    if (!online || !track) return;
    clearTrack();
    halt();
    sendControl(btn.dataset.key);
  };
}
window.addEventListener('pagehide', () => { if (online) pause(); });
window.addEventListener('blur', () => { if (online) { clearTrack(); halt(); } });
for (const type of ['gesturestart','gesturechange','gestureend'])
  pad.addEventListener(type, e => { if (online) e.preventDefault(); }, { passive:false });

function point(e, dot) {
  const box = pad.getBoundingClientRect();
  dot.style.left = (e.clientX - box.left) + 'px';
  dot.style.top = (e.clientY - box.top) + 'px';
  return {x:e.clientX, y:e.clientY, dot};
}
function geometry() {
  const p = Array.from(fingers.values());
  const avg = axis => p.reduce((sum,a) => sum + a[axis],0) / p.length;
  const gap = p.length === 2 ? Math.hypot(p[0].x-p[1].x,p[0].y-p[1].y) : 0;
  return {x:avg('x'), y:avg('y'), gap};
}
function startDrag() {
  if (!gesture?.second || fingers.size !== 1 || gesture.kind !== 'wait') return;
  gesture.kind = 'drag';
  sendControl('down');
  heartbeat = setInterval(() => sendControl('keep'),300);
  $('title').textContent = '拖动中';
  $('hint').textContent = '松手放下';
}
pad.addEventListener('pointerdown', e => {
  if (!online || !track || fingers.has(e.pointerId)) return;
  const braking = pad.classList.contains('gliding') || gesture?.braking;
  const blocked = gesture && !['wait','cursor'].includes(gesture.kind);
  releaseDrag();
  cancelAnimationFrame(draw);
  draw = 0;
  halt();
  const dot = document.createElement('i');
  dot.className = 'contact';
  pad.appendChild(dot);
  pad.setPointerCapture(e.pointerId);
  fingers.set(e.pointerId, point(e, dot));
  const base = geometry(), n = fingers.size;
  const second = n === 1 && tap && e.timeStamp - tap.time < 320 &&
                 Math.hypot(base.x - tap.x,base.y - tap.y) < 32;
  tap = null;
  // 第三指刚落下时，前两指可能已进入滚动。切换前先停止之前的动作。
  const ignore = n > 3 || gesture?.kind === 'done' || (blocked && n !== 3);
  gesture = {base, prev:base, time:e.timeStamp, stamp:e.timeStamp, second, braking,
             kind:ignore ? 'done' : 'wait', rx:0, ry:0, zoom:base.gap, distance:0};
  if (second && !ignore) dragTimer = setTimeout(startDrag,185);
  pad.classList.add('moving');
});
function updateGesture() {
  draw = 0;
  const g = gesture;
  if (!g || g.kind === 'done' || !fingers.size) return;
  const p = geometry(), n = fingers.size;
  const dx = p.x-g.base.x, dy = p.y-g.base.y, gap = p.gap-g.base.gap;
  if (n === 1) {
    if (g.kind === 'wait') {
      if (Math.hypot(dx,dy) < 4) return;
      if (g.second) startDrag();
      else g.kind = 'cursor';
    }
    g.rx += (p.x-g.prev.x) * speed.value / 10;
    g.ry += (p.y-g.prev.y) * speed.value / 10;
    const mx = Math.trunc(g.rx), my = Math.trunc(g.ry);
    g.rx -= mx; g.ry -= my;
    const limit = v => Math.max(-480, Math.min(480,v));
    if (mx || my) sendControl('move ' + limit(mx) + ' ' + limit(my));
  } else if (n === 2) {
    // 同一帧读两指的最终位置，避免先到达的那根手指单独触发缩放。
    if (g.kind === 'wait') {
      const shift = Math.hypot(dx,dy);
      if (Math.abs(gap) >= 12 && Math.abs(gap) > shift * 1.25) g.kind = 'pinch';
      else if (shift >= 6 && shift >= Math.abs(gap) * .75) {
        g.kind = Math.abs(dx) > Math.abs(dy)*1.25 ? 'side' : 'vertical';
        if (g.kind === 'vertical') {
          finger = 'pair';
          y = g.base.y;
          samples.push([g.time,y]);
        }
      } else return;
    }
    if (g.kind === 'vertical') scrollToY(p.y, g.stamp);
    if (g.kind === 'side') {
      g.rx -= (p.x-g.prev.x) * gain.value / 4;
      const amount = Math.trunc(g.rx);
      g.rx -= amount;
      if (amount) sendControl('side ' + Math.max(-360, Math.min(360,amount)));
    }
    if (g.kind === 'pinch' && Math.abs(p.gap-g.zoom) >= 18 && (!g.zoomAt || g.stamp-g.zoomAt >= 65)) {
      sendControl(p.gap > g.zoom ? 'zoom+' : 'zoom-');
      g.zoom = p.gap;
      g.zoomAt = g.stamp;
    }
  } else if (n === 3 && Math.abs(dx) >= 52 && Math.abs(dx) > 1.5*Math.abs(dy)) {
    sendControl(dx < 0 ? 'next' : 'prev');
    g.kind = 'done';
  }
  g.prev = p;
}
pad.addEventListener('pointermove', e => {
  const old = fingers.get(e.pointerId);
  if (!track || !online || !old || !gesture || gesture.kind === 'done') return;
  const p = point(e, old.dot);
  fingers.set(e.pointerId, p);
  gesture.distance += Math.hypot(p.x-old.x,p.y-old.y);
  gesture.stamp = e.timeStamp;
  if (!draw) draw = requestAnimationFrame(updateGesture);
});
function trackEnd(e) {
  const old = fingers.get(e.pointerId);
  if (!old || !gesture) return;
  if (e.type !== 'pointerup') { clearTrack(); halt(); return; }
  if (draw) { cancelAnimationFrame(draw); updateGesture(); }
  const g = gesture;
  const n = fingers.size;
  releaseDrag();
  if (g.kind === 'vertical') {
    finish({pointerId:'pair',type:'pointerup',timeStamp:e.timeStamp});
  } else if (g.kind === 'wait' && !g.braking && e.timeStamp-g.time <= 260 && g.distance <= 12) {
    if (n === 1) {
      sendControl('left');
      tap = {x:old.x, y:old.y, time:e.timeStamp};
    } else if (n === 2) sendControl('right');
  }
  // 抬起第一根手指就结束整组手势，剩余手指离开时不能再点一次。
  g.kind = 'done';
  fingers.delete(e.pointerId);
  old.dot.remove();
  if (!fingers.size) {
    gesture = null;
    pad.classList.remove('moving');
    if (!pad.classList.contains('gliding')) reset();
  }
}
for (const type of ['pointerup','pointercancel','lostpointercapture'])
  pad.addEventListener(type,trackEnd);
