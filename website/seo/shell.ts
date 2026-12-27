// Общая оболочка генерируемых страниц сайта (сценарии и возможности):
// <head>, шапка, мобильное меню, подвал, хлебные крошки, JSON-LD и фабрика
// виртуального плагина Vite. Вынесено из seo/scenarios.ts, чтобы оба раздела
// использовали одну разметку без дублирования.
import { icon, type IconName } from "../src/lib/icons";
import { FEATURES_PATH, PAGES, SCENARIOS_PATH } from "./config";

export const BRANDS = "Дом.ру и Электронный город";
export const INSTALL_URL =
  "https://my.home-assistant.io/redirect/hacs_repository/?owner=gentslava&repository=domru-elektronny-gorod&category=integration";
export const REPO_URL = "https://github.com/gentslava/domru-elektronny-gorod";

export const GH_MARK =
  '<svg class="gh-mark" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/></svg>';

/** Иконка в цветной подложке — та же разметка, что у плиток сайта. */
export const iconHtml = (name: IconName, color: string, large = false): string =>
  `<span class="${large ? "ic lg" : "ic"}" style="--c:${color}" aria-hidden="true">${icon(name)}</span>`;

export const esc = (value: string): string =>
  value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

/** `</script>` внутри строки закрыл бы блок раньше времени. */
export const jsonLd = (data: unknown): string =>
  `<script type="application/ld+json">\n${JSON.stringify(data, null, 2).replace(/</g, "\\u003c")}\n</script>`;

export interface Shell {
  /** Путь от страницы к корню сайта: "../" для хаба, "../../" для вложенной страницы. */
  root: string;
  path: string;
  title: string;
  description: string;
  /** Заголовок для og/twitter — короче title. */
  ogTitle: string;
  jsonLd: unknown[];
  main: string;
}

export function head(s: Shell): string {
  const url = `%SITE_URL%${s.path}`;
  return `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${esc(s.title)}</title>
  <meta name="description" content="${esc(s.description)}" />
  <link rel="canonical" href="${url}" />
  <link rel="icon" type="image/svg+xml" href="${s.root}favicon.svg" />
  <link rel="icon" type="image/png" href="${s.root}icon-192.png" sizes="192x192" />
  <link rel="apple-touch-icon" href="${s.root}apple-touch-icon.png" />
  <meta name="theme-color" content="#0e1014" />

  <meta property="og:type" content="article" />
  <meta property="og:locale" content="ru_RU" />
  <meta property="og:site_name" content="Домофон в Home Assistant" />
  <meta property="og:title" content="${esc(s.ogTitle)}" />
  <meta property="og:description" content="${esc(s.description)}" />
  <meta property="og:url" content="${url}" />
  <meta property="og:image" content="%SITE_URL%og.jpg" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="${esc(s.ogTitle)}" />
  <meta name="twitter:description" content="${esc(s.description)}" />
  <meta name="twitter:image" content="%SITE_URL%og.jpg" />
  ${s.jsonLd.map(jsonLd).join("\n  ")}

  <link rel="preload" href="${s.root}fonts/Unbounded-cyrillic.woff2" as="font" type="font/woff2" crossorigin />
  <link rel="preload" href="${s.root}fonts/GolosText-cyrillic.woff2" as="font" type="font/woff2" crossorigin />

  <link rel="stylesheet" href="${s.root}src/styles/tokens.css" />
  <link rel="stylesheet" href="${s.root}src/styles/site.css" />
</head>`;
}

export function shell(s: Shell): string {
  const r = s.root;
  const featuresHub = `${r}${FEATURES_PATH}`;
  const scenariosHub = `${r}${SCENARIOS_PATH}`;
  return `${head(s)}
<body>
  <a class="skip-link" href="#main">К содержанию</a>

  <header class="top">
    <div class="wrap top-in">
      <a class="wordmark" href="${r}">домофон<span class="dim">·в·</span>home assistant</a>
      <nav class="top-nav" aria-label="Навигация">
        <a href="${featuresHub}">Возможности</a>
        <a href="${scenariosHub}">Сценарии</a>
        <a href="${r}#install">Установка</a>
        <a href="${r}domru/">Дом.ру</a>
        <a href="${r}elektronny-gorod/">Электронный город</a>
        <a class="gh-link" href="${REPO_URL}" data-track="open_github" rel="noopener">${GH_MARK}GitHub</a>
      </nav>
      <button class="theme-toggle" id="theme-toggle" type="button" aria-label="Переключить светлую и тёмную тему">
        <span class="sun" aria-hidden="true">${icon("sun")}</span><span class="moon" aria-hidden="true">${icon("moon")}</span>
      </button>
      <button class="menu-toggle" id="menu-toggle" type="button" aria-label="Открыть меню" aria-expanded="false" aria-controls="site-menu">${icon("menu")}</button>
    </div>
  </header>

  <div class="site-menu" id="site-menu" hidden>
    <div class="menu-head">
      <a class="wordmark" href="${r}">домофон<span class="dim">·в·</span>home assistant</a>
      <button class="menu-toggle" id="menu-close" type="button" aria-label="Закрыть меню">${icon("close")}</button>
    </div>
    <nav class="menu-links" aria-label="Меню">
      <a href="${featuresHub}">Все возможности</a>
      <a href="${scenariosHub}">Все сценарии</a>
      <a href="${r}#install">Как установить</a>
      <a href="${r}#scenario">Как проходит звонок</a>
      <a href="${r}#faq">Вопросы</a>
    </nav>
    <div class="menu-ops">
      <div><a href="${r}domru/">Дом.ру</a><a href="${r}elektronny-gorod/">Электронный город</a><a href="${REPO_URL}" rel="noopener">GitHub</a></div>
      <a class="btn btn-primary" data-track="cta_install" href="${INSTALL_URL}" rel="noopener">Установить через Marketplace</a>
    </div>
  </div>

  <main id="main">
${s.main}
    <section class="final deep" id="cta" aria-label="Установить интеграцию">
      <div class="wrap" data-reveal>
        <div class="lock-mark seal" aria-hidden="true">${icon("unlock")}</div>
        <h2>Установите за пять минут</h2>
        <p class="lead">Бесплатно. Нужен Home Assistant %MIN_HA% или новее и аккаунт Дом.ру или Электронного города.</p>
        <div class="final-ctas">
          <a class="btn btn-primary" data-track="cta_install" href="${INSTALL_URL}" rel="noopener">Установить через Marketplace</a>
        </div>
        <div class="links"><a href="${REPO_URL}" rel="noopener">GitHub</a><a href="${REPO_URL}#readme" rel="noopener">Инструкция</a><a href="https://boosty.to/gentslava" data-track="open_support" rel="noopener">Поддержать автора</a></div>
      </div>
    </section>
  </main>

  <footer class="footer">
    <div class="wrap">
      <div class="footer-in">
        <span>© gentslava · MIT License</span>
        <nav aria-label="Ссылки" style="display:flex;gap:18px;flex-wrap:wrap">
          <a href="${r}">Главная</a>
          <a href="${featuresHub}">Возможности</a>
          <a href="${scenariosHub}">Сценарии</a>
          <a href="${r}domru/">Дом.ру</a>
          <a href="${r}elektronny-gorod/">Электронный город</a>
          <a class="gh-link" href="${REPO_URL}" rel="noopener">GitHub</a>
          <a href="${REPO_URL}/issues" rel="noopener">Issues</a>
        </nav>
      </div>
      <p class="legal">Неофициальный проект сообщества. Он не связан с ООО «Новотелеком» («Электронный город»), АО «ЭР-Телеком Холдинг» («Дом.ру») и Nabu Casa (Home Assistant). Названия операторов нужны, чтобы показать совместимость. Имена устройств в коде — заготовки: замените их на свои.</p>
    </div>
  </footer>

  <script type="module" src="${r}src/scenario-page.ts"></script>
</body>
</html>
`;
}

export const crumbsHtml = (items: { name: string; href?: string }[]): string =>
  `<nav class="crumbs" aria-label="Навигационная цепочка">
            <ol>
              ${items
                .map((i) =>
                  i.href
                    ? `<li><a href="${i.href}">${esc(i.name)}</a></li>`
                    : `<li><span aria-current="page">${esc(i.name)}</span></li>`,
                )
                .join("\n              ")}
            </ol>
          </nav>`;

export const breadcrumbLd = (items: { name: string; url: string }[]) => ({
  "@context": "https://schema.org",
  "@type": "BreadcrumbList",
  itemListElement: items.map((i, index) => ({
    "@type": "ListItem",
    position: index + 1,
    name: i.name,
    item: i.url,
  })),
});

/** Собирает description из полных предложений, не выходя за limit. */
export function fitSentences(source: string, tail: string, limit: number): string | undefined {
  const sentences = source.match(/[^.!?]+[.!?]+/g)?.map((s) => s.trim()) ?? [source.trim()];
  let text = "";
  for (const sentence of sentences) {
    const next = text ? `${text} ${sentence}` : sentence;
    if (`${next} ${tail}`.length > limit) break;
    text = next;
  }
  return text ? `${text} ${tail}` : undefined;
}

/** Минимум dev-сервера Vite, который нужен виртуальным плагинам страниц. */
export interface DevServer {
  middlewares: {
    use(
      fn: (
        req: { url?: string; originalUrl?: string },
        res: { setHeader(name: string, value: string): void; end(body: string): void },
        next: (err?: unknown) => void,
      ) => void,
    ): void;
  };
  transformIndexHtml(url: string, html: string, originalUrl?: string): Promise<string>;
}

export interface VirtualPagesOptions {
  name: string;
  /** Префикс пути в `PAGES` (например, `"scenarios/"` или `"features/"`). */
  prefix: string;
  source: (path: string) => string | undefined;
  transformHtml: (html: string) => string;
}

/**
 * Общая фабрика Vite-плагина для виртуальных страниц (`scenarios/`, `features/`):
 * отдаёт разметку как входы Rollup и как страницы dev-сервера и подставляет
 * маркеры в статические страницы через `transformIndexHtml`.
 */
export function virtualPagesPlugin(opts: VirtualPagesOptions) {
  let root = "";
  const generated = new Map<string, string>();
  const pathOf = (id: string): string | undefined => generated.get(id.split("?")[0] ?? "");

  return {
    name: opts.name,
    enforce: "pre" as const,
    configResolved(config: { root: string }) {
      root = config.root.replace(/\/?$/, "/");
      generated.clear();
      for (const page of PAGES) {
        if (page.generated && page.path.startsWith(opts.prefix)) {
          generated.set(`${root}${page.file}`, page.path);
        }
      }
    },
    resolveId(id: string) {
      return pathOf(id) !== undefined ? id : null;
    },
    load(id: string) {
      const path = pathOf(id);
      return path === undefined ? null : opts.source(path) ?? null;
    },
    configureServer(server: DevServer) {
      server.middlewares.use((req, res, next) => {
        const url = (req.url ?? "").split("?")[0] ?? "";
        const html = opts.source(url.replace(/^\//, ""));
        if (html === undefined) return next();
        server
          .transformIndexHtml(url, html, req.originalUrl)
          .then((out) => {
            res.setHeader("Content-Type", "text/html; charset=utf-8");
            res.end(out);
          })
          .catch(next);
      });
    },
    transformIndexHtml(html: string) {
      return opts.transformHtml(html);
    },
  };
}
