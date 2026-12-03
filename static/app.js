const $ = (id) => document.getElementById(id);
const QUALITIES = {
  video: [["best", "Best quality"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"], ["360", "360p (smallest)"]],
  audio: [["320", "320 kbps (best)"], ["192", "192 kbps"], ["128", "128 kbps (smallest)"]],
};

const type = () => document.querySelector("input[name=type]:checked").value;
function fillQuality() {
  $("quality").innerHTML = QUALITIES[type()].map(([v, t]) => `<option value="${v}">${t}</option>`).join("");
  if (type() === "audio") $("quality").value = "192";
}
document.querySelectorAll("input[name=type]").forEach((r) => r.addEventListener("change", fillQuality));
fillQuality();

function status(msg, cls = "") { $("status").textContent = msg; $("status").className = cls; }
const fmt = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "");

$("paste").onclick = async () => {
  try { $("url").value = (await navigator.clipboard.readText()).trim(); loadInfo(); }
  catch { $("url").focus(); }
};

let lastInfoUrl = "";
async function loadInfo() {
  const url = $("url").value.trim();
  if (!url || url === lastInfoUrl) return;
  lastInfoUrl = url;
  status("Looking up the link…");
  try {
    const r = await fetch("/api/info", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Couldn't read that link.");
    $("thumb").src = d.thumbnail || "";
    $("title").textContent = d.title;
    $("meta").textContent = [d.site, d.uploader, fmt(d.duration)].filter(Boolean).join(" · ");
    $("preview").hidden = false;
    status("Ready. Pick video or audio and press Download.", "ok");
  } catch (e) {
    $("preview").hidden = true;
    status(e.message, "error");
  }
}
$("url").addEventListener("change", loadInfo);
$("url").addEventListener("paste", () => setTimeout(loadInfo, 50));
$("form").addEventListener("submit", (e) => { e.preventDefault(); $("go").click(); });

$("go").onclick = async () => {
  const url = $("url").value.trim();
  if (!url) return status("Please paste a link first.", "error");
  $("go").disabled = true;
  status("Preparing your file… this can take a minute for long videos.");
  try {
    const qs = new URLSearchParams({ url, type: type(), quality: $("quality").value });
    const r = await fetch(`/api/download?${qs}`);
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.error || `Download failed (${r.status}).`);
    }
    const blob = await r.blob();
    const cd = r.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i);
    const name = m ? decodeURIComponent(m[1]) : (type() === "audio" ? "audio.mp3" : "video.mp4");
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    status("Done! Your download has started.", "ok");
  } catch (e) {
    status(e.message, "error");
  } finally {
    $("go").disabled = false;
  }
};
