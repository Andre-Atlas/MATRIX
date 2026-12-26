#!/usr/bin/env python3
"""Mapa das telas da web, tirado do código: menu, rotas da API de cada tela e links entre telas.

    python3 scripts/perf/ui_map.py                 # Markdown na saída padrão
    python3 scripts/perf/ui_map.py --json mapa.json

É leitura estática do que está escrito em `apps/web/src`: segue os imports de cada `page.tsx` até os componentes e
procura `href`, `router.push` e chamadas à API. Um endereço montado em pedaços pode escapar; o número serve para
comparar a mesma web antes e depois de uma mudança de menu ou de ligação entre telas.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[2] / "apps" / "web" / "src"
_IMPORT = re.compile(r"""from\s+["']([^"']+)["']|import\(\s*["']([^"']+)["']\s*\)""")
_LINK = re.compile(r"""(?:href=\{?|href:\s*|\bpush\(|\breplace\(|redirect\(|return\s+)\s*["'`](/(?!/|api/)[^"'`]*)["'`]""")
_API = re.compile(r"""["'`]/?api/v1/([^"'`?\s]*)""")
_PROXY = re.compile(r"""proxy(?:<[^(]*>)?\(\s*["']\w+["'],\s*["'`]([^"'`?]*)""")
_NAV = re.compile(r"""href:\s*"([^"]+)",\s*label:\s*"([^"]+)"(?:,\s*also:\s*\[([^\]]*)\])?""")
_GROUP = re.compile(r"""group:\s*"([^"]+)\"""")


_FUNCTION = re.compile(r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:\([^)]*\)|\w+)(?::\s*[^=]+)?\s*=>)")
_PATH = re.compile(r"""["'`](/(?!/|api/|_next)[a-z][^"'`\s?]*)""")


def path_helpers(files: dict[str, str]) -> dict[str, set[str]]:
    """Funções que montam endereços (`sourceHref`, `originLinks`…): nome -> endereços escritos no corpo delas ou das
    funções desse tipo que elas chamam."""
    helpers: dict[str, set[str]] = {}
    calls: dict[str, set[str]] = {}
    for text in files.values():
        marks = list(_FUNCTION.finditer(text))
        for mark, following in zip(marks, [*marks[1:], None], strict=False):
            name = mark[1] or mark[2]
            if re.search(r"\w(?:Href|Links?)$", name):
                body = text[mark.end() : following.start() if following else len(text)]
                helpers.setdefault(name, set()).update(_PATH.findall(body))
                calls.setdefault(name, set()).update(re.findall(r"\b(\w+(?:Href|Links?))\(", body))
    for _ in range(3):  # uma função que chama outra que chama outra
        for name, called in calls.items():
            for other in called & helpers.keys():
                helpers[name] |= helpers[other]
    return {name: paths for name, paths in helpers.items() if paths}


def _holes(text: str) -> str:
    return re.sub(r"\$\{[^}]*\}", "*", text)


def read_sources(src: Path) -> dict[str, str]:
    files = {}
    for path in sorted([*src.rglob("*.ts"), *src.rglob("*.tsx")]):
        name = path.relative_to(src).as_posix()
        if ".test." not in name and not path.name.startswith(("mock", "sota-mock")):
            files[name] = path.read_text(encoding="utf-8")
    return files


def _resolve(importer: str, target: str, files: dict[str, str]) -> str | None:
    if target.startswith("@/"):
        base = target[2:]
    elif target.startswith("."):
        parts = importer.split("/")[:-1]
        for piece in target.split("/"):
            if piece == "..":
                parts = parts[:-1]
            elif piece != ".":
                parts.append(piece)
        base = "/".join(parts)
    else:
        return None
    return next((base + end for end in ("", ".ts", ".tsx", "/index.ts", "/index.tsx") if base + end in files), None)


def reachable(page: str, files: dict[str, str]) -> set[str]:
    """A tela, seus componentes e as funções de `lib` que ela importa direta ou indiretamente (menos o menu)."""
    seen: set[str] = set()
    pending = [page]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for match in _IMPORT.finditer(files[name]):
            found = _resolve(name, match[1] or match[2], files)
            if found and found not in seen:
                pending.append(found)
    return seen


def route_of(page: str) -> str:
    pieces = [p for p in page.removeprefix("app/").removesuffix("page.tsx").split("/") if p and not p.startswith("(")]
    return "/" + "/".join("*" if p.startswith("[") else p for p in pieces)


def match_route(link: str, routes: list[str]) -> str | None:
    """A tela a que um link leva; as fixas ganham das que têm parâmetro."""
    path = _holes(link).split("?")[0].split("#")[0]
    path = re.sub(r"(?<=[^/])\*.*$", "", path) if not re.search(r"/\*", path) else path
    pieces = [p for p in path.split("/") if p]
    best = None
    for route in routes:
        parts = [p for p in route.split("/") if p]
        catch_all = parts[-1:] == ["*"] and len(pieces) >= len(parts)
        if len(parts) != len(pieces) and not catch_all:
            continue
        if all(a == b or a == "*" for a, b in zip(parts, pieces, strict=False)):
            fixed = sum(a != "*" for a in parts)
            if best is None or fixed > best[0]:
                best = (fixed, route)
    return best[1] if best else None


def build(src: Path = SRC) -> dict[str, Any]:
    files = read_sources(src)
    # Desde os menus em grupos o menu mora em `lib/nav.ts`; antes era uma lista no layout.
    source = files.get("lib/nav.ts") or files["app/(app)/layout.tsx"]
    source = source.split("export const SECTIONS")[0]
    menu = [{"href": h, "label": text, "also": re.findall(r'"([^"]+)"', also)} for h, text, also in _NAV.findall(source)]
    # Operations e Settings já ficavam fora da lista principal: não contam, para comparar o antes com o depois.
    menu = [m for m in menu if m["href"] not in ("/operations", "/settings")]
    groups = [g for g in _GROUP.findall(source) if g != "System"]
    pages = {route_of(name): name for name in files if name.startswith("app/(app)/") and name.endswith("/page.tsx")}
    routes = sorted(pages)
    helpers = path_helpers(files)
    screens: dict[str, Any] = {}
    for route in routes:
        code = [(n, files[n]) for n in reachable(pages[route], files)]
        written = [m for n, text in code if not n.startswith("lib/") for m in _LINK.findall(text)]
        written += [
            path for n, text in code if not n.startswith("lib/")
            for name, paths in helpers.items() if re.search(rf"\b{name}\(|<{name}\b", text) for path in paths
        ]
        links = {match_route(m, routes) for m in written}
        # Só os componentes: a `lib` é compartilhada e traria rotas de outras telas.
        own = [text for n, text in code if not n.startswith("lib/")]
        api = {_holes(m).strip("/") for text in own for m in (*_API.findall(text), *_PROXY.findall(text))}
        screens[route] = {
            "file": pages[route],
            "links": sorted(x for x in links if x and x != route),
            "api": sorted(x for x in api if x and not x.startswith("*")),
        }
    owner = {path: m["href"] for m in menu if m["href"] != "/" for path in (m["href"], *m["also"])}
    areas = set(owner.values())

    def area(route: str) -> str:
        return next((owner[p] for p in sorted(owner, key=len, reverse=True) if route == p or route.startswith(p + "/")), route)

    leaves = {a: sorted({area(x) for r in routes if area(r) == a for x in screens[r]["links"]} - {a}) for a in sorted(areas)}
    arrives = {a: sorted(b for b, to in leaves.items() if a in to) for a in leaves}
    return {
        "menu": menu,
        "screens": screens,
        "areas": {a: {"leads_to": leaves[a], "reached_from": arrives[a]} for a in leaves},
        "totals": {
            "menu_items": len(menu),
            "menu_groups": len(groups),
            "screens": len(screens),
            "area_links": sum(len(v) for v in leaves.values()),
            "areas_without_exit": sorted(a for a, v in leaves.items() if not v),
            "areas_only_by_menu": sorted(a for a, v in arrives.items() if not v),
        },
    }


def render(result: dict[str, Any]) -> str:
    totals = result["totals"]

    def names(items: list[str]) -> str:
        return ", ".join(f"`{x}`" for x in items) or "—"

    where = f"em {totals['menu_groups']} grupos" if totals["menu_groups"] else "numa lista só"
    lines = [
        f"- Itens no menu principal: **{totals['menu_items']}**, {where}.",
        f"- Telas: **{totals['screens']}**.",
        f"- Ligações entre áreas diferentes do menu: **{totals['area_links']}**.",
        f"- Áreas sem nenhuma saída para outra área ({len(totals['areas_without_exit'])}): {names(totals['areas_without_exit'])}.",
        f"- Áreas a que só se chega pelo menu ({len(totals['areas_only_by_menu'])}): {names(totals['areas_only_by_menu'])}.",
        "", "| Área do menu | Leva a | Chega-se de |", "|---|---|---|",
    ]
    lines += [f"| `{a}` | {names(v['leads_to'])} | {names(v['reached_from'])} |" for a, v in result["areas"].items()]
    lines += ["", "| Tela | Rotas da API que o código dela cita |", "|---|---|"]
    lines += [f"| `{route}` | {names(s['api'])} |" for route, s in result["screens"].items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--src", type=Path, default=SRC)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    result = build(args.src)
    if args.json:
        args.json.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(render(result), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
