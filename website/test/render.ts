// Прогон страниц через плагины из самого vite.config, в том же порядке, что
// при сборке. Через конфиг, а не напрямую через функции: снятие плагина из
// `plugins: [...]` должно ронять тесты, а не оставлять их зелёными.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

/** Минимум плагина, который нужен тестам. */
export interface ConfigPlugin {
  name?: string;
  transformIndexHtml?: unknown;
  generateBundle?: unknown;
}

const siteRoot = fileURLToPath(new URL("../", import.meta.url));

export const readSite = (relative: string) =>
  readFileSync(`${siteRoot}${relative}`, "utf8");

type HtmlHook = (html: string) => string;

interface GeneratorPlugin {
  configResolved(config: { root: string }): void;
  resolveId(id: string): string | null;
  load(id: string): string | null;
}

/**
 * Исходник страницы, как его видит сборка: файл с диска или разметка,
 * которую отдаёт один из генераторов виртуальных страниц в vite.config
 * (`eg-feature-pages`, `eg-scenario-pages`) через resolveId + load.
 */
export async function pageSource(page: { file: string; generated?: boolean }): Promise<string> {
  if (!page.generated) return readSite(page.file);
  const fullPath = `${siteRoot}${page.file}`;
  for (const raw of await configPlugins()) {
    const plugin = raw as unknown as Partial<GeneratorPlugin>;
    if (typeof plugin.resolveId !== "function" || typeof plugin.load !== "function") continue;
    plugin.configResolved?.({ root: siteRoot });
    const id = plugin.resolveId(fullPath);
    if (!id) continue;
    const html = plugin.load(id);
    if (html) return html;
  }
  throw new Error(`Ни один плагин vite.config не отдал страницу ${page.file}`);
}

export async function configPlugins(): Promise<ConfigPlugin[]> {
  const config = (await import("../vite.config")).default;
  return ((config as { plugins?: unknown[] }).plugins ?? []) as ConfigPlugin[];
}

export async function findPlugin(name: string): Promise<ConfigPlugin | undefined> {
  return (await configPlugins()).find((p) => p?.name === name);
}

export async function renderPage(html: string): Promise<string> {
  let out = html;
  for (const plugin of await configPlugins()) {
    const hook = plugin?.transformIndexHtml as HtmlHook | undefined;
    if (typeof hook === "function") out = hook(out);
  }
  return out;
}

/** Содержимое всех блоков JSON-LD страницы, уже разобранное. */
export function jsonLdBlocks(html: string): Record<string, unknown>[] {
  return [
    ...html.matchAll(
      /<script type="application\/ld\+json">([\s\S]*?)<\/script>/g,
    ),
  ].map((m) => JSON.parse(m[1] ?? ""));
}
