"use strict";
// Sphere face: two eyes, each a 10-point polygon (5 top y, 5 bottom y in %, left to right) plus a size.
// Same point count in every expression, so CSS can tween clip-path between them (spring-like easing in style.css).
const FLAT_TOP = [0, 0, 0, 0, 0], FLAT_BOT = [100, 100, 100, 100, 100];
// e: [width px, height px, top ys, bottom ys] for the LEFT eye; right = mirrored unless `r` is given. x = gaze shift px.
const EXPR = {
  notr:      { e: [11, 16, FLAT_TOP, FLAT_BOT] },
  dikkatli:  { e: [12, 18, FLAT_TOP, FLAT_BOT] },
  mutlu:     { e: [14, 12, [45, 10, 0, 10, 45], [100, 55, 40, 55, 100]] },
  odakli:    { e: [12, 9, FLAT_TOP, FLAT_BOT] },
  bakiyor:   { e: [13, 19, FLAT_TOP, FLAT_BOT], x: -2 },
  merakli:   { e: [12, 17, FLAT_TOP, FLAT_BOT], r: [12, 20, FLAT_TOP, FLAT_BOT] },
  supheci:   { e: [14, 13, [45, 34, 23, 12, 0], FLAT_BOT], r: [12, 19, FLAT_TOP, FLAT_BOT] },
  yorgun:    { e: [15, 6, [40, 25, 10, 0, 0], FLAT_BOT] },
  uykulu:    { e: [16, 2, FLAT_TOP, FLAT_BOT] },
  uzgun:     { e: [12, 16, [60, 45, 30, 15, 0], FLAT_BOT] },
  rahatsiz:  { e: [14, 9, [0, 12, 25, 38, 50], FLAT_BOT] },
  saskin:    { e: [14, 26, FLAT_TOP, FLAT_BOT] },
  dusunceli: { e: [12, 10, FLAT_TOP, FLAT_BOT], x: 4 },
  sessiz:    { e: [14, 5, FLAT_TOP, FLAT_BOT] },
};
// engine state -> expression (PRD 6.5)
const STATE_FACE = {
  loading: "uykulu", idle: "notr", listening: "dikkatli", transcribing: "odakli", thinking: "dusunceli",
  working: "odakli", speaking: "bakiyor", waiting: "merakli",
};

function clipOf(top, bot) {
  const xs = [0, 25, 50, 75, 100];
  const pts = xs.map((x, i) => `${x}% ${top[i]}%`).concat(xs.slice().reverse().map((x, i) => `${x}% ${bot[4 - i]}%`));
  return `polygon(${pts.join(", ")})`;
}
const mirror = ([w, h, top, bot]) => [w, h, top.slice().reverse(), bot.slice().reverse()];

function setFace(name) {
  const ex = EXPR[name] || EXPR.notr;
  const face = document.getElementById("face");
  face.dataset.expr = name;
  face.querySelectorAll(".eye").forEach((eye, i) => {
    const [w, h, top, bot] = i === 0 ? ex.e : ex.r || mirror(ex.e);
    eye.style.width = w + "px";
    eye.style.height = h + "px";
    eye.style.clipPath = clipOf(top, bot);
  });
  face.querySelector(".eyes").style.transform = `translateX(${ex.x || 0}px)`;
}

// A short expression (error, interrupt) that falls back to the state's face.
let faceTimer = null;
function flashFace(name, ms = 2500) {
  clearTimeout(faceTimer);
  setFace(name);
  faceTimer = setTimeout(() => setFace(STATE_FACE[window.currentState] || "notr"), ms);
}

// Blink now and then while the face is calm.
setInterval(() => {
  const face = document.getElementById("face");
  if (!["notr", "dikkatli", "bakiyor", "merakli"].includes(face.dataset.expr)) return;
  face.classList.add("blink");
  setTimeout(() => face.classList.remove("blink"), 140);
}, 4200);
