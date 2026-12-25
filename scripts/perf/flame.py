"""Flame graphs do MATRIX só com a biblioteca padrão: amostrador de pilhas Python, leitor de perfis do Node
e do navegador (`.cpuprofile`) e um HTML autônomo, com zoom, busca e modo de diferença.

Por que um amostrador próprio: no macOS o `py-spy` e o `austin` pedem `sudo` para ler outro processo, e nenhum
dos dois está nas dependências do projeto. Este roda dentro do processo medido, numa thread, e lê
`sys._current_frames()` a cada `interval` segundos.

O que ele vê e o que não vê:
- cada amostra conta uma vez para CADA thread, então o total é tempo de relógio somado por thread, não CPU;
- a amostra só acontece quando a thread do amostrador pega o GIL. Uma extensão em C que segura o GIL por muito
  tempo aparece na linha Python que a chamou, nunca por dentro;
- a thread medida só larga o GIL no banco, na rede ou quando o `switch interval` vence. Com o padrão do Python (5 ms), a
  amostra cairia quase sempre no banco; por isso o amostrador baixa o intervalo para 0,1 ms enquanto roda. Isso
  custa algum desempenho, e é mais um motivo para o perfil nunca virar número de benchmark;
- cada amostra recebe um estado pela função do topo: `exec` (código Python, ou C que segura o GIL), `io`
  (banco, HTTP, arquivo, socket) ou `idle` (thread parada à espera de trabalho). `idle` fica fora do gráfico
  e é contado no cabeçalho. `exec` inclui a espera pelo GIL: com várias threads, some mais que 100 %.

Formato em disco: "collapsed stacks" (`raiz;filho;folha N`), o mesmo do flamegraph.pl e do speedscope.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

# (trecho do arquivo, funções) que, no topo da pilha, dizem que a thread só espera trabalho.
_IDLE: tuple[tuple[str, frozenset[str]], ...] = (
    ("concurrent/futures/thread.py", frozenset({"_worker"})),
    ("anyio/_backends/_asyncio.py", frozenset({"run"})),
    ("asyncio/runners.py", frozenset({"run"})),
    ("asyncio/base_events.py", frozenset({"run_forever", "run_until_complete", "_run_once"})),
    ("uvicorn/", frozenset({"run", "asyncio_run"})),
    ("matrix_server/ingest/queue.py", frozenset({"_take"})),
    ("matrix_server/gateway/tracing.py", frozenset({"_run", "_take"})),
    ("matrix_server/workers/runner.py", frozenset({"_slot_loop", "run_forever", "_liveness_loop", "_loop"})),
    ("socketserver.py", frozenset({"serve_forever"})),
)
# Primitivas de espera: quem espera de verdade é a primeira função fora destes arquivos.
_WAIT_FILES = ("threading.py", "queue.py", "selectors.py")
_WAIT_FUNCS = frozenset({"wait", "_wait_for_tstate_lock", "join", "get", "select", "acquire", "_wait"})
_IO: tuple[str, ...] = (
    "sqlalchemy/engine/default.py", "psycopg/", "psycopg_binary/", "urllib3/", "http/client.py", "socket.py",
    "ssl.py", "httpcore/", "clickhouse_connect/driver/httpclient.py", "subprocess.py",
)
_IO_FUNCS = frozenset({
    "do_execute", "do_executemany", "do_commit", "do_rollback", "do_ping", "do_begin", "wait", "wait_async", "execute",
    "readinto", "recv", "recv_into", "send", "sendall", "read", "read_bytes", "write", "connect", "getresponse",
    "_read_status", "create_connection", "fetchall", "fetchone", "communicate", "commit", "rollback",
})
IDLE, IO, EXEC = "idle", "io", "exec"


def short_path(filename: str) -> str:
    """Caminho curto e igual em qualquer máquina: a partir do pacote, sem a pasta do usuário."""
    name = filename.replace("\\", "/")
    for marker in ("/site-packages/", "/dist-packages/", "/server/src/", "/sdk/python/src/", "/scripts/"):
        if marker in name:
            return name.rsplit(marker, 1)[1]
    match = re.search(r"/lib/python3\.\d+t?/(.+)$", name)
    if match:
        return match.group(1)
    return name.rsplit("/", 1)[-1]


def classify(stack: list[tuple[str, str]]) -> str:
    """Estado de uma pilha (raiz primeiro) de `(arquivo curto, função)`."""
    if not stack:
        return IDLE
    i = len(stack) - 1
    waited = False
    while i >= 0 and stack[i][0] in _WAIT_FILES and stack[i][1] in _WAIT_FUNCS:
        waited = True
        i -= 1
    if i < 0:
        return IDLE
    path, func = stack[i]
    for part, funcs in _IDLE:
        if part in path and func in funcs:
            return IDLE
    if waited:
        return IDLE if path in ("threading.py", "queue.py") else IO  # alguém do código espera outra thread
    if func in _IO_FUNCS and any(part in path for part in _IO):
        return IO
    return EXEC


SWITCH_INTERVAL = 0.0001


class StackSampler:
    """Amostra as threads deste processo até `stop()`. Não importa nada do MATRIX."""

    def __init__(self, interval: float = 0.005) -> None:
        if interval <= 0:
            raise ValueError("interval must be positive")
        self.interval = interval
        self.stacks: Counter[str] = Counter()
        self.states: Counter[str] = Counter()
        self.ticks = 0
        self.started_at = 0.0
        self.seconds = 0.0
        self._switch = sys.getswitchinterval()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="matrix-perf-sampler", daemon=True)

    def start(self) -> StackSampler:
        self.started_at = time.perf_counter()
        self._switch = sys.getswitchinterval()
        sys.setswitchinterval(SWITCH_INTERVAL)
        self._thread.start()
        return self

    def _run(self) -> None:
        me = threading.get_ident()
        next_at = time.perf_counter()
        while not self._stop.is_set():
            self.sample(skip=me)
            next_at += self.interval
            delay = next_at - time.perf_counter()
            if delay <= 0:  # atrasou: não tenta recuperar as amostras perdidas
                next_at = time.perf_counter()
                delay = self.interval / 10
            self._stop.wait(delay)

    def sample(self, skip: int | None = None) -> None:
        names = {t.ident: re.sub(r"[-_]?\d+$", "", t.name) for t in threading.enumerate()}
        self.ticks += 1
        for ident, frame in sys._current_frames().items():
            if ident == skip:
                continue
            stack: list[tuple[str, str]] = []
            current: Any = frame
            while current is not None:
                code = current.f_code
                stack.append((short_path(code.co_filename), code.co_qualname.replace(".<locals>", "")))
                current = current.f_back
            stack.reverse()
            state = classify([(p, q.rsplit(".", 1)[-1]) for p, q in stack])
            self.states[state] += 1
            if state == IDLE:
                continue
            thread = names.get(ident, "thread").replace(";", ",")
            frames = [f"{p}:{q}".replace(";", ",") for p, q in stack]
            self.stacks[";".join([f"[{thread}]", *frames, f"({state})"])] += 1

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(5)
        sys.setswitchinterval(self._switch)
        self.seconds = time.perf_counter() - self.started_at

    def meta(self) -> dict[str, Any]:
        """`ticks_expected` contra `ticks`: quanto o amostrador ficou sem o GIL."""
        return {
            "interval_ms": self.interval * 1000,
            "seconds": round(self.seconds, 2),
            "ticks": self.ticks,
            "ticks_expected": int(self.seconds / self.interval) if self.seconds else 0,
            "states": dict(self.states),
        }


# ---- arquivos -------------------------------------------------------------------------------------


def write_folded(path: Path, stacks: Counter[str]) -> None:
    """`.gz` no nome comprime (dez vezes menor): é assim que a medição fica guardada no repositório."""
    data = "".join(f"{stack} {count}\n" for stack, count in sorted(stacks.items())).encode()
    path.write_bytes(gzip.compress(data, mtime=0) if path.suffix == ".gz" else data)


def read_folded(path: Path) -> Counter[str]:
    out: Counter[str] = Counter()
    data = path.read_bytes()
    for line in (gzip.decompress(data) if path.suffix == ".gz" else data).decode().splitlines():
        stack, _, count = line.rpartition(" ")
        if stack and count.isdigit():
            out[stack] += int(count)
    return out


def cpuprofile_to_folded(profile: dict[str, Any]) -> Counter[str]:
    """Perfil do V8 (`node --cpu-prof`, `Profiler.stop` do navegador): peso em microssegundos, `(idle)` fora."""
    nodes = {n["id"]: n for n in profile["nodes"]}
    parent: dict[int, int] = {child: n["id"] for n in profile["nodes"] for child in n.get("children", ())}
    weight: Counter[int] = Counter()
    for node_id, delta in zip(profile.get("samples", ()), profile.get("timeDeltas", ()), strict=False):
        weight[node_id] += max(int(delta), 0)

    def label(node: dict[str, Any]) -> str:
        frame = node["callFrame"]
        url = re.sub(r"^file://|\?.*$", "", frame.get("url") or "")
        url = re.sub(r"^https?://[^/]+", "", url)
        url = url.rsplit("/node_modules/", 1)[-1].rsplit("/apps/web/", 1)[-1]
        if len(url) > 60:
            url = "…" + url[-59:]
        name = frame.get("functionName") or "(anônima)"
        return (f"{url}:{name}" if url else name).replace(";", ",").replace("\n", " ")

    out: Counter[str] = Counter()
    for node_id, micros in weight.items():
        if not micros or nodes[node_id]["callFrame"].get("functionName") == "(idle)":
            continue
        frames: list[str] = []
        current: int | None = node_id
        while current is not None:
            frames.append(label(nodes[current]))
            current = parent.get(current)
        out[";".join(reversed(frames))] += micros
    return out


def prune(stacks: Counter[str], min_share: float = 0.0005) -> Counter[str]:
    """Corta os ramos com menos de `min_share` do total; o peso deles fica na função que os chamou."""
    prefixes: Counter[str] = Counter()
    for stack, count in stacks.items():
        at = stack.find(";")
        while at != -1:
            prefixes[stack[:at]] += count
            at = stack.find(";", at + 1)
        prefixes[stack] += count
    floor = sum(stacks.values()) * min_share
    out: Counter[str] = Counter()
    for stack, count in stacks.items():
        kept = stack
        while prefixes[kept] < floor and ";" in kept:
            kept = kept.rpartition(";")[0]
        out[kept] += count
    return out


# ---- leitura --------------------------------------------------------------------------------------


def _is_marker(frame: str) -> bool:
    return frame in ("(exec)", "(io)")


def top_functions(stacks: Counter[str], limit: int = 25) -> list[dict[str, Any]]:
    """Por função: `self` (no topo da pilha) e `total` (em qualquer ponto, uma vez por amostra)."""
    own: Counter[str] = Counter()
    total: Counter[str] = Counter()
    everything = sum(stacks.values())
    for stack, count in stacks.items():
        frames = [f for f in stack.split(";") if not _is_marker(f)]
        if not frames:
            continue
        own[frames[-1]] += count
        for frame in set(frames):
            total[frame] += count
    names = {n for n, _ in own.most_common(limit)} | {
        n for n, _ in total.most_common(limit * 4) if "matrix_" in n
    }
    rows = [
        {
            "function": name,
            "self_pct": round(100 * own[name] / everything, 2),
            "total_pct": round(100 * total[name] / everything, 2),
        }
        for name in names
    ]
    rows.sort(key=lambda r: (-r["self_pct"], -r["total_pct"], r["function"]))
    return rows


def _tree(stacks: Counter[str], base: Counter[str] | None) -> dict[str, Any]:
    root: dict[str, Any] = {"n": "tudo", "v": 0, "b": 0, "c": {}}
    for index, source in enumerate((stacks, base or Counter())):
        key = "b" if index else "v"
        for stack, count in source.items():
            node = root
            node[key] += count
            for frame in stack.split(";"):
                node = node["c"].setdefault(frame, {"n": frame, "v": 0, "b": 0, "c": {}})
                node[key] += count

    def pack(node: dict[str, Any]) -> dict[str, Any]:
        out = {"n": node["n"], "v": node["v"]}
        if base is not None:
            out["b"] = node["b"]
        children = [pack(c) for _, c in sorted(node["c"].items()) if c["v"]]
        if children:
            out["c"] = children
        return out

    return pack(root)


_HTML = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
:root{color-scheme:light dark;--bg:#fff;--fg:#18181b;--mute:#52525b;--line:#d4d4d8}
@media(prefers-color-scheme:dark){:root{--bg:#18181b;--fg:#f4f4f5;--mute:#a1a1aa;--line:#3f3f46}}
body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:13px/1.45 system-ui,sans-serif}
h1{font-size:16px;margin:0 0 4px}p{margin:0 0 8px;color:var(--mute)}
.bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0}
input,button{font:inherit;color:inherit;background:transparent;border:1px solid var(--line);border-radius:4px;padding:3px 8px}
#info{min-height:2.9em;font-family:ui-monospace,monospace;font-size:12px;overflow-wrap:anywhere}
#g{position:relative;width:100%}
#g button{position:absolute;height:17px;padding:0 3px;border:0;border-radius:1px;overflow:hidden;white-space:nowrap;
text-align:left;font:11px/17px ui-monospace,monospace;color:#18181b;cursor:pointer;box-shadow:inset 0 0 0 .5px #0003}
#g button:focus-visible{outline:2px solid #2563eb;z-index:2}#g .up{opacity:.45}#g .hit{background:#c084fc!important}
</style></head><body><h1>__TITLE__</h1><p>__SUBTITLE__</p>
<div class="bar"><button id="reset" type="button">Ver tudo</button>
<input id="q" type="search" placeholder="Buscar função ou arquivo" aria-label="Buscar função ou arquivo"><span id="found"></span></div>
<div id="info" role="status">Passe o mouse ou o foco numa barra; clique para aproximar.</div><div id="g"></div>
<script id="d" type="application/json">__DATA__</script><script>
const D=JSON.parse(document.getElementById("d").textContent),G=document.getElementById("g"),I=document.getElementById("info"),
Q=document.getElementById("q"),diff="b" in D,H=18;let path=[D];
const pct=(a,b)=>(b?100*a/b:0).toFixed(2)+" %";
function color(n){if(diff){const a=D.v?n.v/D.v:0,b=D.b?n.b/D.b:0,d=Math.max(-1,Math.min(1,(a-b)*8));
 const k=Math.round(235-120*Math.abs(d));return d>0?`rgb(245,${k},${k})`:d<0?`rgb(${k},${k},245)`:"#e4e4e7"}
 if(n.n==="(io)")return"#7dd3fc";if(n.n==="(exec)")return"#fdba74";if(n.n[0]==="[")return"#d4d4d8";
 let h=0;for(const c of n.n.split(":")[0])h=(h*31+c.charCodeAt(0))>>>0;
 return n.n.startsWith("matrix_")?`hsl(${8+h%26} 88% ${66+h%10}%)`:`hsl(${42+h%16} 72% ${72+h%10}%)`}
function text(n){let t=n.n+" — "+pct(n.v,D.v)+" do total ("+n.v+")";if(diff)t+=" · antes "+pct(n.b,D.b);return t}
function draw(){G.textContent="";const W=G.clientWidth,q=Q.value.trim().toLowerCase(),out=[];let depth=0,hit=0;
 const put=(n,x,w,y,up,p)=>{const b=document.createElement("button");b.type="button";b.textContent=n.n;b.title=text(n);b.setAttribute("aria-label",text(n));
  b.style.cssText=`left:${x}px;width:${Math.max(w-.5,.5)}px;top:${y*H}px;background:${color(n)}`;if(up)b.className="up";
  if(q&&n.n.toLowerCase().includes(q))b.classList.add("hit");b.onmouseenter=b.onfocus=()=>{I.textContent=text(n)};
  b.onclick=()=>{path=p;draw()};out.push(b);depth=Math.max(depth,y)};
 path.slice(0,-1).forEach((n,i)=>put(n,0,W,i,true,path.slice(0,i+1)));
 const walk=(n,x,w,y,p)=>{if(w<1.2)return;put(n,x,w,y,false,p);let at=x;for(const c of n.c||[]){const cw=w*c.v/n.v;walk(c,at,cw,y+1,[...p,c]);at+=cw}};
 const top=path[path.length-1];walk(top,0,W,path.length-1,path);G.append(...out);G.style.height=(depth+1)*H+"px";
 if(q){const cnt=n=>n.n.toLowerCase().includes(q)?n.v:(n.c||[]).reduce((s,c)=>s+cnt(c),0);hit=cnt(D)}
 document.getElementById("found").textContent=q?pct(hit,D.v)+" das amostras":""}
document.getElementById("reset").onclick=()=>{path=[D];draw()};Q.oninput=draw;addEventListener("resize",draw);draw();
</script></body></html>
"""


def render_html(stacks: Counter[str], title: str, subtitle: str = "", base: Counter[str] | None = None) -> str:
    """HTML autônomo. Com `base` (o antes), a cor é a diferença de participação: vermelho subiu, azul caiu."""
    import html

    data = json.dumps(_tree(stacks, base), ensure_ascii=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    page = _HTML.replace("__TITLE__", html.escape(title)).replace("__SUBTITLE__", html.escape(subtitle))
    return page.replace("__DATA__", data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera o HTML de um flame graph (.folded ou .cpuprofile).")
    parser.add_argument("profile", type=Path)
    parser.add_argument("--base", type=Path, help="perfil do antes: desenha a diferença")
    parser.add_argument("--title", default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    def load(path: Path) -> Counter[str]:
        if path.suffix == ".cpuprofile":
            return cpuprofile_to_folded(json.loads(path.read_text(encoding="utf-8")))
        return read_folded(path)

    base = load(args.base) if args.base else None
    args.out.write_text(render_html(load(args.profile), args.title or args.profile.stem, base=base), encoding="utf-8")
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
