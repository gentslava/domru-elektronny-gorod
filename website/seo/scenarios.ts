// Страницы сценариев: хаб `scenarios/` и страница `scenarios/<id>/` на
// каждый сценарий из src/data/automations.ts. HTML собирается при сборке из
// тех же данных, что показывает остров, — второй копии текста нет. Файлов на
// диске нет: плагин отдаёт разметку как входы Rollup и как страницы dev-сервера.
// Правила — в docs/seo.md.
import {
  AUTOMATIONS,
  DIFFICULTY_LABELS,
  type AutomationRecipe,
} from "../src/data/automations";
import { codeBlockHtml } from "../src/lib/code-markup";
import { recipeIconHtml } from "../src/lib/recipe-icons";
import { orderRecipes } from "../src/lib/recipe-link";
import { DESCRIPTION_MAX, SCENARIOS_PATH, SOFTWARE_APPLICATION, TITLE_MAX } from "./config";
import {
  BRANDS,
  breadcrumbLd,
  crumbsHtml,
  esc,
  fitSentences,
  iconHtml,
  shell,
  virtualPagesPlugin,
} from "./shell";

/** Сколько сценариев предлагает блок «Другие сценарии». */
const MORE_COUNT = 6;
/** Метка статичного списка сценариев в разметке главной и операторов. */
export const SCENARIO_LIST_MARKER = "<!-- eg:scenario-list -->";

export const scenarioUrl = (recipe: AutomationRecipe): string =>
  `%SITE_URL%${SCENARIOS_PATH}${recipe.id}/`;

/**
 * title страницы: запрос, бренды и Home Assistant; если с брендами длиннее
 * TITLE_MAX — без брендов (они остаются в description и на странице).
 * Слишком длинный `seo` роняет сборку, а не обрезается в выдаче.
 */
export function scenarioTitle(recipe: AutomationRecipe): string {
  const title = [`${recipe.seo} — ${BRANDS} в Home Assistant`, `${recipe.seo} — Home Assistant`].find(
    (t) => t.length <= TITLE_MAX,
  );
  if (!title) throw new Error(`Сценарии: seo «${recipe.seo}» не помещается в title (${TITLE_MAX})`);
  return title;
}

const DESCRIPTION_TAIL = `Код для Home Assistant: ${BRANDS}.`;

/**
 * description: первые предложения объяснения сценария, пока всё помещается
 * в DESCRIPTION_MAX, и бренды. Предложения не режутся посередине — сниппет
 * читается целиком; если не помещается и первое, сборка падает.
 */
export function scenarioDescription(recipe: AutomationRecipe): string {
  const text = fitSentences(recipe.story, DESCRIPTION_TAIL, DESCRIPTION_MAX);
  if (!text) throw new Error(`Сценарии: первое предложение «${recipe.id}» не помещается в description`);
  return text;
}

const GROUPS: { title: string; test: (r: AutomationRecipe) => boolean }[] = [
  { title: "Когда звонят в домофон", test: (r) => r.category === "ring" && r.kind !== "dashboard" },
  { title: "Панели Home Assistant", test: (r) => r.kind === "dashboard" },
  { title: "Другие автоматизации", test: (r) => r.category !== "ring" && r.kind !== "dashboard" },
];

const groupOf = (recipe: AutomationRecipe): string =>
  GROUPS.find((g) => g.test(recipe))?.title ?? "";

/** Карточка-ссылка на сценарий: иконка, название, первая фраза объяснения. */
export function scenarioCard(recipe: AutomationRecipe, href: string): string {
  const first = recipe.story.match(/[^.!?]+[.!?]+/)?.[0]?.trim() ?? recipe.story;
  return `<li><a class="scn-card" href="${href}">${recipeIconHtml(recipe.id)}<span><span class="scn-card-t">${esc(recipe.title)}</span><span class="scn-card-s">${esc(first)}</span></span></a></li>`;
}

/* ---------------- Страница сценария ---------------- */

/** Сценарии для блока «Другие»: следующие по списку, по кругу. */
export function moreScenarios(recipe: AutomationRecipe): AutomationRecipe[] {
  const index = AUTOMATIONS.findIndex((r) => r.id === recipe.id);
  return Array.from(
    { length: Math.min(MORE_COUNT, AUTOMATIONS.length - 1) },
    (_, i) => AUTOMATIONS[(index + 1 + i) % AUTOMATIONS.length] as AutomationRecipe,
  );
}

/** Что понадобится: сама интеграция и дополнительные компоненты сценария. */
export const scenarioRequires = (recipe: AutomationRecipe): string[] => [
  `Интеграция «${BRANDS}» в Home Assistant`,
  ...recipe.requires,
];

export function scenarioJsonLd(recipe: AutomationRecipe): unknown[] {
  const url = scenarioUrl(recipe);
  return [
    breadcrumbLd([
      { name: "Домофон в Home Assistant", url: "%SITE_URL%" },
      { name: "Сценарии", url: `%SITE_URL%${SCENARIOS_PATH}` },
      { name: recipe.title, url },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "TechArticle",
      headline: recipe.seo,
      alternativeHeadline: recipe.title,
      description: recipe.story,
      url,
      inLanguage: "ru",
      dependencies: scenarioRequires(recipe).join("; "),
      about: { "@type": "SoftwareApplication", name: SOFTWARE_APPLICATION.name, url: "%SITE_URL%" },
      isPartOf: { "@type": "CollectionPage", url: `%SITE_URL%${SCENARIOS_PATH}` },
      hasPart: {
        "@type": "SoftwareSourceCode",
        programmingLanguage: "YAML",
        runtimePlatform: "Home Assistant",
        codeSampleType: "code snippet",
        text: recipe.yaml,
      },
    },
  ];
}

export function renderScenarioPage(recipe: AutomationRecipe): string {
  const root = "../../";
  const chain = recipe.chain.map((step) => `<li><span>${esc(step)}</span></li>`).join("");
  const requires = scenarioRequires(recipe)
    .map((item, i) =>
      i === 0
        ? `<li>${esc(item)} — <a href="${root}#install">как установить</a></li>`
        : `<li>${esc(item)}</li>`,
    )
    .join("\n              ");
  const entities = recipe.entities.map((e) => `<li><code>${esc(e)}</code></li>`).join("");
  const dashboard =
    recipe.kind === "dashboard"
      ? `\n            <p class="flow-req">Это код вкладки панели Home Assistant, а не автоматизации.</p>`
      : "";
  const more = moreScenarios(recipe)
    .map((r) => scenarioCard(r, `../${r.id}/`))
    .join("\n          ");

  const main = `
    <section class="hero hero-sub scn-hero" id="hero" aria-label="Сценарий">
      <div class="wrap">
        ${crumbsHtml([
          { name: "Домофон в Home Assistant", href: root },
          { name: "Сценарии", href: "../" },
          { name: recipe.title },
        ])}
        <div class="scn-title">${recipeIconHtml(recipe.id, true)}<h1>${esc(recipe.seo)}</h1></div>
        <p class="lead">${esc(recipe.story)}</p>
        <div class="hero-badges"><span class="badge diff-${recipe.difficulty}">${DIFFICULTY_LABELS[recipe.difficulty]}</span><span class="chip">${esc(groupOf(recipe))}</span><span class="chip">${BRANDS}</span></div>
        <ol class="scn-chain" aria-label="Как работает">${chain}</ol>
      </div>
    </section>

    <section class="station" id="code" aria-label="Код сценария">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <div class="scn-grid">
          <div class="scn-side">
            <h2>Замените на свои</h2>
            <p class="scn-ents-lead">Имена устройств в коде — заготовки. Подставьте имена из своего Home Assistant.</p>
            <ul class="scn-ents">${entities}</ul>
            <h2>Что понадобится</h2>
            <ul class="scn-list">
              ${requires}
            </ul>
          </div>
          <div class="scn-code">
            <h2>Код</h2>${dashboard}
            ${codeBlockHtml(recipe.yaml, recipe.id)}
          </div>
        </div>
      </div>
    </section>

    <section class="station" id="operators" aria-label="Операторы">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Для Дом.ру и Электронного города</h2>
        <p class="lead">Интеграция одна на оба оператора: у Дом.ру и Электронного города общий сервер. Вход — тем же аккаунтом, что в приложении.</p>
        <ul class="scn-ops">
          <li><a class="scn-card" href="${root}domru/">${iconHtml("intercom", "var(--accent)")}<span><span class="scn-card-t">Дом.ру</span><span class="scn-card-s">Аккаунт приложения «Умный Дом.ру»</span></span></a></li>
          <li><a class="scn-card" href="${root}elektronny-gorod/">${iconHtml("intercom", "var(--success)")}<span><span class="scn-card-t">Электронный город</span><span class="scn-card-s">Аккаунт приложения «Мой Дом»</span></span></a></li>
          <li><a class="scn-card" href="${root}#install">${iconHtml("zap", "var(--warn)")}<span><span class="scn-card-t">Как установить</span><span class="scn-card-s">Ответьте на пять вопросов — покажем, что сделать</span></span></a></li>
        </ul>
      </div>
    </section>

    <section class="station" id="more" aria-label="Другие сценарии">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Другие сценарии</h2>
        <ul class="scn-cards">
          ${more}
        </ul>
        <p class="scn-all"><a href="../">Все сценарии — ${AUTOMATIONS.length}</a></p>
      </div>
    </section>
`;

  return shell({
    root,
    path: `${SCENARIOS_PATH}${recipe.id}/`,
    title: scenarioTitle(recipe),
    description: scenarioDescription(recipe),
    ogTitle: recipe.seo,
    jsonLd: scenarioJsonLd(recipe),
    main,
  });
}

/* ---------------- Хаб ---------------- */

export const HUB_TITLE = "Сценарии домофона Дом.ру и Электронного города в Home Assistant";
export const HUB_H1 = "Готовые сценарии для домофона";
export const HUB_DESCRIPTION =
  "Автоматизации для домофона Дом.ру и Электронного города в Home Assistant: пуш с кадром, «Алиса, открой», свет, планшет в прихожей, баланс. Готовый YAML.";

export function hubJsonLd(): unknown[] {
  const url = `%SITE_URL%${SCENARIOS_PATH}`;
  return [
    breadcrumbLd([
      { name: "Домофон в Home Assistant", url: "%SITE_URL%" },
      { name: "Сценарии", url },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "CollectionPage",
      name: HUB_H1,
      description: HUB_DESCRIPTION,
      url,
      inLanguage: "ru",
      mainEntity: {
        "@type": "ItemList",
        itemListElement: AUTOMATIONS.map((r, i) => ({
          "@type": "ListItem",
          position: i + 1,
          name: r.title,
          url: scenarioUrl(r),
        })),
      },
    },
  ];
}

export function renderScenarioHub(): string {
  const groups = GROUPS.map((g) => {
    const items = AUTOMATIONS.filter(g.test);
    if (!items.length) return "";
    return `
    <section class="station" aria-label="${esc(g.title)}">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>${esc(g.title)}</h2>
        <ul class="scn-cards">
          ${items.map((r) => scenarioCard(r, `./${r.id}/`)).join("\n          ")}
        </ul>
      </div>
    </section>`;
  }).join("\n");

  const main = `
    <section class="hero hero-sub scn-hero" id="hero" aria-label="Главное">
      <div class="wrap">
        ${crumbsHtml([{ name: "Домофон в Home Assistant", href: "../" }, { name: "Сценарии" }])}
        <h1>${HUB_H1} <span class="nobr">в&nbsp;Home Assistant</span></h1>
        <p class="lead">Автоматизации и панели для интеграции «${BRANDS}». Откройте сценарий, скопируйте код и замените имена устройств на свои.</p>
      </div>
    </section>
${groups}
`;

  return shell({
    root: "../",
    path: SCENARIOS_PATH,
    title: HUB_TITLE,
    description: HUB_DESCRIPTION,
    ogTitle: HUB_H1,
    jsonLd: hubJsonLd(),
    main,
  });
}

/* ---------------- Статичный список в секции «Готовые сценарии» ---------------- */

/**
 * Список сценариев со ссылками на их страницы — в HTML главной и страниц
 * операторов. Его видят поисковики и посетители без JS; остров заменяет его
 * интерактивной библиотекой. Порядок — тот же, что у острова.
 */
export function renderScenarioList(html: string): string {
  if (!html.includes(SCENARIO_LIST_MARKER)) return html;
  const match = html.match(/<div class="auto-rows" id="auto-rows"([^>]*)>\s*<!-- eg:scenario-list -->/);
  const attrs = match?.[1] ?? "";
  const base = attrs.match(/\bdata-scenarios="([^"]+)"/)?.[1];
  if (!match || !base) {
    throw new Error(
      `Сценарии: метка ${SCENARIO_LIST_MARKER} должна стоять в <div class="auto-rows" id="auto-rows" data-scenarios="…">`,
    );
  }
  const first = attrs.match(/\bdata-first="([^"]+)"/)?.[1];
  const items = orderRecipes(AUTOMATIONS, first)
    .map(
      (r) =>
        `<li><a href="${base}${r.id}/">${recipeIconHtml(r.id)}<span>${esc(r.title)}</span></a></li>`,
    )
    .join("");
  return html.replace(SCENARIO_LIST_MARKER, `<ul class="auto-static">${items}</ul>`);
}

/** Строки llms.txt: страница каждого сценария и его объяснение. */
export const scenarioLlmsList = (): string =>
  AUTOMATIONS.map((r) => `- [${r.seo}](${scenarioUrl(r)}): ${r.story}`).join("\n");

/* ---------------- Плагин ---------------- */

/** Разметка сгенерированной страницы по её пути от корня сайта. */
export function scenarioSource(path: string): string | undefined {
  if (path === SCENARIOS_PATH) return renderScenarioHub();
  const recipe = AUTOMATIONS.find((r) => `${SCENARIOS_PATH}${r.id}/` === path);
  return recipe ? renderScenarioPage(recipe) : undefined;
}

/**
 * Плагин страниц сценариев. В сборке страницы — виртуальные входы Rollup
 * (`<root>/scenarios/<id>/index.html`); на dev-сервере те же страницы отдаёт
 * middleware. Статичный список сценариев подставляет transformIndexHtml.
 */
export const scenarioPages = () =>
  virtualPagesPlugin({
    name: "eg-scenario-pages",
    prefix: SCENARIOS_PATH,
    source: scenarioSource,
    transformHtml: renderScenarioList,
  });
