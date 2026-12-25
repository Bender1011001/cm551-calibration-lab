const data = JSON.parse(document.getElementById("trace-data").textContent);
const $ = (id) => document.getElementById(id),
  rows = data.packets;
const fmt = (x) => x.toLocaleString("en-US"),
  deg = (x) => (x < 0 ? "−" : "") + ((Math.abs(x) * 3) / 256).toFixed(2) + "°";
let test = false,
  timer = null,
  ex = 0;
const set = (k, s) => ($(k).textContent = s);
function plot() {
  const mode = test ? ["active", "held"] : ["recorded", "simulated"];
  const g = $("chart"),
    w = g.clientWidth,
    h = g.clientHeight,
    L = 32,
    R = w - 12,
    T = 15,
    B = h - 31;
  const i = +$("frame").value,
    r = rows[i],
    x = (j) => L + (rows[j].ms / 206) * (R - L),
    diff = (j, k) => rows[j][k] - rows[0][k],
    y = (j, k) => T - (diff(j, k) * (3 / 256) * (B - T)) / 8;
  const line = (x, y, X, Y, c) =>
    '<line x1="' + x + '" x2="' + X + '" y1="' + y + '" y2="' + Y + '" stroke="' + c + '"/>';
  const text = (x, y, s, a = "end") =>
    '<text x="' +
    x +
    '" y="' +
    y +
    '" text-anchor="' +
    a +
    '" font-size="12" font-family="Consolas,monospace" fill="#bfd6cb">' +
    s +
    "</text>";
  g.setAttribute("viewBox", [0, 0, w, h].join(" "));
  let html = "";
  for (let n = 0; n <= 8; n += 2) {
    const yy = T + (n * (B - T)) / 8;
    html += line(L, yy, R, yy, "#33534e") + text(L - 8, yy + 4, (n ? "−" : "") + n);
  }
  for (let t of w < 460 ? [0, 100, 206] : [0, 40, 80, 120, 160, 206]) {
    const xx = L + (t / 206) * (R - L);
    html += text(xx, h - 6, t + " ms", t === 0 ? "start" : t === 206 ? "end" : "middle");
  }
  for (const [q, k] of mode.entries()) {
    const d =
      "M" +
      x(0) +
      " " +
      y(0, k) +
      rows
        .slice(1)
        .map((_, i) => "H" + x(i + 1) + "V" + y(i + 1, k))
        .join("");
    const c = q ? "#8cdec4" : "#ff9866";
    html +=
      '<path d="' +
      d +
      '" fill="none" stroke="' +
      c +
      '" stroke-width="3" stroke-linejoin="round" ' +
      (q ? 'stroke-dasharray="7 5"' : "") +
      "/>";
  }
  html += line(x(i), T - 6, x(i), B, "#c4d6cc");
  for (const [q, k] of mode.entries()) {
    html +=
      '<circle cx="' +
      x(i) +
      '" cy="' +
      y(i, k) +
      '" r="' +
      (q ? 4.5 : 7) +
      '" fill="' +
      (q ? "#8cdec4" : "#ff9866") +
      '" stroke="#102d2b" stroke-width="1.75"/>';
  }
  g.innerHTML = html;
  set("stamp", i + 1 + " / 28 · " + r.ms + " ms");
  $("frame").setAttribute("aria-valuetext", $("stamp").textContent);
  set("delta", deg(diff(i, mode[0])));
  set("second", deg(diff(i, mode[1])));
  set("fuel", fmt(test ? Math.min(r.test_converted, 4087) : r.fuel));
  set("load", fmt(test ? r.test_load : r.load));
  set("correction", fmt(test ? r.held_correction : r.correction));
  set(
    "age",
    test
      ? "Active correction at this packet was " + fmt(r.test_correction) + "."
      : r.load_age
      ? "Timing used an earlier load selection than fuel."
      : "Fuel and timing used the same load selection."
  );
  $("prev").disabled = i === 0;
  $("next").disabled = i === 27;
}
function stop() {
  clearInterval(timer);
  timer = null;
  set("play", "▶");
  $("play").setAttribute("aria-label", "Play the packet sequence");
}
function go(i) {
  $("frame").value = i;
  plot();
}
function mode(flag) {
  stop();
  test = flag;
  $("drive").setAttribute("aria-pressed", String(!flag));
  $("test").setAttribute("aria-pressed", String(flag));
  set("key1", flag ? "Normal lookup" : "Truck recording");
  set("key2", flag ? "Held correction" : "SW4 replay");
  set("boxKey", flag ? "Normal lookup" : "Truck timing change");
  set("other", flag ? "Held change" : "Replay change");
  set("fuelLabel", flag ? "Model fuel" : "Recorded fuel");
  set("corrLabel", flag ? "Held correction" : "Correction");
  $("chartNote").innerHTML = flag
    ? "<b>Separate control.</b> Both runs use the same constant speed and the same rising pedal input. Holding the table output fixed removes the 6.86° drop. The traces show simulated commands."
    : "<b>What the truck recorded.</b> Timing fell 7.03° at constant commanded fuel. The model used earlier pump speeds and a synthetic pedal ramp. Its timing fell 6.82°, with 0.27° mean absolute error over 28 packets. The actual pedal history is unknown.";
  plot();
}
$("drive").onclick = () => mode(false);
$("test").onclick = () => mode(true);
$("tryTest").onclick = () => {
  go(27);
  mode(true);
};
$("frame").oninput = () => {
  stop();
  plot();
};
for (const [id, step] of [
  ["prev", -1],
  ["next", 1],
])
  $(id).onclick = () => {
    stop();
    go(+$("frame").value + step);
  };
$("play").onclick = () => {
  if (timer) {
    stop();
    return;
  }
  if (+$("frame").value === 27) go(0);
  set("play", "Ⅱ");
  $("play").setAttribute("aria-label", "Pause playback");
  timer = setInterval(() => {
    go(+$("frame").value + 1);
    if (+$("frame").value === 27) stop();
  }, 250);
};
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stop();
});
function point(e) {
  const b = $("chart").getBoundingClientRect(),
    t = ((e.clientX - b.left - 32) / (b.width - 44)) * 206;
  stop();
  go(rows.reduce((j, r, i) => (Math.abs(r.ms - t) < Math.abs(rows[j].ms - t) ? i : j), 0));
}
$("chart").onpointerdown = (e) => {
  e.currentTarget.setPointerCapture(e.pointerId);
  point(e);
};
$("chart").onpointermove = (e) => {
  if (e.buttons === 1) point(e);
};
function show() {
  const a = data.arrivals[ex],
    p = +$("position").value,
    delay = p >= a.blocked && p < a.resumed;
  const latest = p >= a.threshold;
  $("needle").style.left =
    "clamp(0px, calc(" + (100 * p) / (a.positions - 1) + "% - 1px), 100% - 3px)";
  set("completed", p + " complete");
  set("output", fmt(latest ? a.new : a.old));
  set("which", latest ? "Updated word" : "Previous word");
  $("position").setAttribute(
    "aria-valuetext",
    p + " instructions complete, timing word " + (latest ? a.new : a.old)
  );
  set(
    "detail",
    delay
      ? "The scheduler temporarily blocks this interrupt. The CPU accepts it after instruction " +
          a.resumed +
          " and reads the previous word."
      : "The truck recorded " +
          fmt(a.observed) +
          " at packet " +
          a.packet +
          ". Its exact arrival position inside the processor is unknown."
  );
}
function pick(i) {
  ex = i;
  const a = data.arrivals[ex],
    w = (100 * a.threshold) / (a.positions - 1);
  $("position").max = a.positions - 1;
  $("position").value = a.threshold - 1;
  $("leftBand").style.width = w + "%";
  $("rightBand").style.width = 100 - w + "%";
  set("leftBand", fmt(a.old));
  set("rightBand", fmt(a.new));
  set("extent", fmt(a.positions) + " positions");
  for (const j of [0, 1]) $("case" + j).setAttribute("aria-pressed", String(i === j));
  show();
}
$("case0").onclick = () => pick(0);
$("case1").onclick = () => pick(1);
$("position").oninput = show;
for (const [id, v] of [
  ["before", 590],
  ["after", 591],
  ["masked", 138],
])
  $(id).onclick = () => {
    $("position").value = v;
    show();
  };
// Build a causal prediction for every eligible return interval. Store its distance
// to either boundary so that a margin change never re-fits the clock.
function collect(values, period) {
  const all = [],
    errors = [],
    row = new Float64Array(512),
    col = new Float64Array(512);
  let t = 0,
    x = 0,
    y = 0,
    count = 0;
  for (const v of values) {
    if (v === 0) {
      t = 0;
      x = 0;
      y = 0;
      count = 0;
      continue;
    }
    const dt = Math.abs(v);
    if (dt <= 19) {
      if (count >= 512) {
        const age = (Math.atan2(y, x) * period) / (2 * Math.PI) - t;
        const wait = ((age % period) + period) % period || period;
        const distance = Math.min(wait - dt, period - wait);
        all.push(distance);
        if (v < 0) errors.push(distance);
      }
      if (v < 0) {
        const idx = count % 512,
          angle = (2 * Math.PI * (t + dt * 0.5)) / period;
        if (count >= 512) {
          x -= row[idx];
          y -= col[idx];
        }
        row[idx] = Math.cos(angle);
        col[idx] = Math.sin(angle);
        x += row[idx];
        y += col[idx];
        count++;
      }
    }
    t += dt;
  }
  return { all, errors };
}
const intervals = JSON.parse(document.getElementById("change-data").textContent);
const series = {
  measured: collect(intervals, 1000 / 50.131351),
  control: collect(intervals, 19.968),
};
function score() {
  const margin = +$("margin").value / 100;
  set("mvalue", margin.toFixed(2) + " ms");
  $("margin").setAttribute("aria-valuetext", margin.toFixed(2) + " milliseconds");
  for (const [key, s] of Object.entries(series)) {
    const total = s.all.filter((d) => d > margin).length,
      errors = s.errors.filter((d) => d > margin).length;
    const ratio = (100 * errors) / total;
    set(
      key + "Score",
      fmt(errors) + " wrong / " + fmt(total) + " predicted holds · " + ratio.toFixed(2) + "%"
    );
    $(key + "Rate").style.width = ratio + "%";
    if (key === "measured")
      set(
        "coverage",
        "The measured period yields hold predictions for " +
          ((100 * total) / s.all.length).toFixed(1) +
          "% of " +
          fmt(s.all.length) +
          " eligible intervals. Bars show the share of those predictions that were wrong."
      );
  }
}
$("margin").oninput = score;
score();
mode(false);
pick(0);
new ResizeObserver(plot).observe($("chart"));

function packetCsv(packets) {
  // The held and normal correction trials form a separate, constant-speed pair.
  const fields = [
    ["elapsed_ms", "ms"],
    ["recorded_fuel_word", "fuel"],
    ["recorded_timing_word", "recorded"],
    ["replay_timing_word", "simulated"],
    ["replay_load", "load"],
    ["replay_correction", "correction"],
    ["constant_speed_normal_word", "active"],
    ["constant_speed_held_word", "held"],
  ];
  return [
    ["packet", ...fields.map(([heading]) => heading)].join(","),
    ...packets.map((r, i) => [i + 1, ...fields.map(([, key]) => r[key])].join(",")),
    "",
  ].join("\r\n");
}

$("exportTrace").onclick = () => {
  const data = new Blob([packetCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(data);
  const link = document.createElement("a");
  link.download = "cm551-206ms.csv";
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
