// @vitest-environment node
// The interface is in English (the names approved on 2026-12-25). Portuguese stays in comments, tests and mock data; a
// Portuguese word in anything a person reads or a screen reader speaks fails here.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { parseAst, transformWithEsbuild } from "vite";
import { describe, expect, it } from "vitest";

const ROOT = join(__dirname, "..");
const ACCENTS = /[ãõçáéíóúâêôà]/i;
/** Words with no accent and no English meaning in this app. */
const WORDS =
  /(?<![\w./-])(de|da|dos|das|na|uma|um|que|os|mais|por|ou|amostra|amostras|peso|pausado|sessão|juízes|sucesso|origem|disponibilidade|nenhum|nenhuma|buscar|rota|rotas|criar|criada|salvar|salva|apagar|editar|cancelar|fechar|limpar|ocultar|focar|pontos|dados|sem|com|para|chamada|chamadas|provedor|provedores|modelo|modelos|detectado|janela|erro|erros|notas|juiz|todos|todas|exibindo|simulado|simulada|ativo|inativo|falhas|custo|economia|resultados)(?![\w/-]|\.[a-z])/i;

const files = (readdirSync(ROOT, { recursive: true, encoding: "utf8" }) as string[])
  .map((f) => f.replaceAll("\\", "/"))
  .filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) && !/(^|\/)(mock-|sota-mocks)/.test(f));

/** Every string a file can show: JSX text, attributes, literals and template pieces. Compiling drops the comments. */
async function texts(file: string): Promise<string[]> {
  const { code } = await transformWithEsbuild(readFileSync(join(ROOT, file), "utf8"), file, { loader: file.endsWith("x") ? "tsx" : "ts", jsx: "automatic", sourcemap: false });
  const out: string[] = [];
  const visit = (node: unknown) => {
    if (Array.isArray(node)) return node.forEach(visit);
    if (!node || typeof node !== "object") return;
    const n = node as { type?: string; value?: unknown };
    if (n.type === "Literal" && typeof n.value === "string") out.push(n.value);
    else if (n.type === "TemplateElement") out.push((n.value as { cooked: string | null }).cooked ?? "");
    Object.values(node).forEach(visit);
  };
  visit(parseAst(code).body);
  return out;
}

const portuguese = (text: string) => ACCENTS.test(text) || WORDS.test(text);

describe("interface language", () => {
  it("knows Portuguese from English", () => {
    for (const t of ["Nenhuma rota A/B ainda", "Latência p50", "3 de 5 chamadas", "Limpar filtros"]) expect(portuguese(t)).toBe(true);
    for (const t of ["Clear filters", "example.com", "Model registry", "/api/v1/gateway/routes", "co.uk"]) expect(portuguese(t)).toBe(false);
  });

  it("every screen text is in English", async () => {
    expect(files.length).toBeGreaterThan(200);
    const found = (await Promise.all(files.map(async (f) => (await texts(f)).filter(portuguese).map((t) => `${f}: ${t.trim().slice(0, 80)}`)))).flat();
    expect(found).toEqual([]);
  }, 30_000);
});
