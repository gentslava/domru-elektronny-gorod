// Страницы возможностей (seo/features.ts): хаб /features/, 12 страниц
// /features/<id>/ и единая сетка #features на главной и страницах операторов.
import { describe, expect, it } from "vitest";

import { AUTOMATIONS } from "../src/data/automations";
import {
  FEATURE_CATEGORIES,
  FEATURES,
  featureCardSummary,
  type FeatureOperator,
} from "../src/data/features";
import {
  DESCRIPTION_MAX,
  FEATURES_PATH,
  PAGES,
  SCENARIOS_PATH,
  SITE_URL,
  TITLE_MAX,
} from "../seo/config";
import {
  featureDescription,
  featureTitle,
  moreFeatures,
  renderFeaturesGrid,
} from "../seo/features";
import { htmlToText, seo } from "../seo/plugin";
import { configPlugins, jsonLdBlocks, pageSource, readSite, renderPage } from "./render";

const decode = (html: string): string =>
  html
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");

const byType = (html: string, type: string) =>
  jsonLdBlocks(html).filter((b) => b["@type"] === type);

const section = (html: string, id: string): string =>
  html.match(new RegExp(`<section[^>]*id="${id}"[\\s\\S]*?</section>`))?.[0] ?? "";

const hrefs = (html: string): string[] =>
  [...html.matchAll(/<a\b[^>]*\bhref="([^"]+)"/g)].map((m) => m[1] as string);

const resolve = (href: string, pagePath: string): string => {
  const url = new URL(href, `${SITE_URL}${pagePath}`);
  url.hash = "";
  return url.href;
};

const featurePath = (id: string) => `${FEATURES_PATH}${id}/`;
const automationIds = new Set(AUTOMATIONS.map((r) => r.id));

const pages = await Promise.all(
  FEATURES.map(async (feature) => {
    const page = PAGES.find((p) => p.path === featurePath(feature.id));
    const html = page ? await renderPage(await pageSource(page)) : "";
    return { feature, page, html };
  }),
);
const hubPage = PAGES.find((p) => p.path === FEATURES_PATH);
const hub = hubPage ? await renderPage(await pageSource(hubPage)) : "";

describe("состав возможностей", () => {
  it("ровно 12 возможностей, на каждую — страница, плюс хаб; лишних нет", () => {
    expect(FEATURES).toHaveLength(12);
    const generated = PAGES.filter((p) => p.generated && p.path.startsWith(FEATURES_PATH))
      .map((p) => p.path)
      .sort();
    const expected = [FEATURES_PATH, ...FEATURES.map((f) => featurePath(f.id))].sort();
    expect(generated).toEqual(expected);
  });

  it("id, title и seo всех возможностей уникальны", () => {
    expect(new Set(FEATURES.map((f) => f.id)).size).toBe(FEATURES.length);
    expect(new Set(FEATURES.map((f) => f.title)).size).toBe(FEATURES.length);
    expect(new Set(FEATURES.map((f) => f.seo)).size).toBe(FEATURES.length);
  });

  it("плагин eg-feature-pages стоит до eg-seo, а eg-version-placeholders — последним", async () => {
    const names = (await configPlugins()).map((p) => p?.name);
    const featIdx = names.indexOf("eg-feature-pages");
    const seoIdx = names.indexOf("eg-seo");
    const verIdx = names.indexOf("eg-version-placeholders");
    expect(featIdx).toBeGreaterThanOrEqual(0);
    expect(seoIdx).toBeGreaterThan(featIdx);
    expect(verIdx).toBe(names.length - 1);
  });
});

describe.each(pages)("страница возможности $feature.id", ({ feature, page, html }) => {
  it("title, description, canonical — в пределах длины и без плейсхолдеров", () => {
    const title = decode(html.match(/<title>([^<]*)<\/title>/)?.[1] ?? "");
    const description = decode(
      html.match(/<meta name="description" content="([^"]*)"/)?.[1] ?? "",
    );
    const canonical = html.match(/<link rel="canonical" href="([^"]*)"/)?.[1] ?? "";

    expect(page).toBeDefined();
    expect(canonical).toBe(`${SITE_URL}${featurePath(feature.id)}`);
    expect(title).toBe(featureTitle(feature));
    expect(title.length).toBeLessThanOrEqual(TITLE_MAX);
    expect(title.startsWith(`${feature.seo} — `)).toBe(true);
    expect(title).toMatch(/Home Assistant$/);
    expect(description).toBe(featureDescription(feature));
    expect(description.length).toBeLessThanOrEqual(DESCRIPTION_MAX);
    expect(description).toMatch(/Home Assistant/);
    expect(description).toMatch(/Дом\.ру/);
    expect(description).toMatch(/Электронн/);
    expect(html).not.toMatch(/%[A-Z][A-Z0-9_]*%/);
  });

  it("H1, вводка, визуал, «Где найти», шаги и «Важно знать»", () => {
    expect(htmlToText(html.match(/<h1>([\s\S]*?)<\/h1>/)?.[1] ?? "")).toBe(feature.seo);
    expect(decode(html.match(/<p class="lead">([^<]*)<\/p>/)?.[1] ?? "")).toBe(feature.lead);

    const visual = section(html, "visual");
    expect(visual).not.toContain("%ROOT%");
    expect(htmlToText(visual.match(/<figcaption>([\s\S]*?)<\/figcaption>/)?.[1] ?? "")).toBe(
      feature.visual.caption,
    );

    const where = section(html, "where");
    expect(htmlToText(where)).toContain(feature.whereInHa.menuPath);
    expect(htmlToText(where)).toContain(feature.whereInHa.summary);
    for (const item of feature.whereInHa.items) {
      expect(htmlToText(where)).toContain(item);
    }

    const steps = section(html, "steps");
    expect(steps.match(/<li>/g)).toHaveLength(feature.steps.length);
    for (const step of feature.steps) {
      expect(htmlToText(steps)).toContain(step.title);
    }

    const notes = section(html, "notes");
    expect(notes.match(/<li>/g)).toHaveLength(feature.goodToKnow.length);
  });

  it("пример конфигурации (если задан) — полный YAML в .code-block", () => {
    const example = section(html, "example");
    if (!feature.exampleCode) {
      expect(example).toBe("");
      return;
    }
    const code = decode(example.match(/<pre><code>([\s\S]*?)<\/code><\/pre>/)?.[1] ?? "");
    expect(code).toBe(feature.exampleCode.yaml);
  });

  it("связанные сценарии существуют в AUTOMATIONS и ведут на /scenarios/<id>/", () => {
    for (const id of feature.relatedScenarios) {
      expect(automationIds.has(id), `сценарий ${id}`).toBe(true);
    }
    const sec = section(html, "scenarios");
    if (!feature.relatedScenarios.length) {
      expect(sec).toBe("");
      return;
    }
    const links = hrefs(sec).map((h) => resolve(h, featurePath(feature.id)));
    expect(links).toEqual(
      feature.relatedScenarios.map((id) => `${SITE_URL}${SCENARIOS_PATH}${id}/`),
    );
  });

  it("JSON-LD: BreadcrumbList, TechArticle и FAQPage совпадают с видимым", () => {
    const [crumbs, ...moreCrumbs] = byType(html, "BreadcrumbList");
    const [article, ...moreArticles] = byType(html, "TechArticle");
    const items = crumbs?.itemListElement as { name: string; item: string; position: number }[];
    const visibleCrumbs = [
      ...(html.match(/<nav class="crumbs"[\s\S]*?<\/nav>/)?.[0] ?? "").matchAll(
        /<li>([\s\S]*?)<\/li>/g,
      ),
    ].map((m) => htmlToText(m[1] ?? ""));

    expect(moreCrumbs).toHaveLength(0);
    expect(moreArticles).toHaveLength(0);
    expect(items.map((i) => i.item)).toEqual([
      SITE_URL,
      `${SITE_URL}${FEATURES_PATH}`,
      `${SITE_URL}${featurePath(feature.id)}`,
    ]);
    expect(items.map((i) => i.position)).toEqual([1, 2, 3]);
    expect(items.map((i) => i.name)).toEqual(visibleCrumbs);

    expect(article).toMatchObject({
      headline: feature.seo,
      alternativeHeadline: feature.title,
      description: feature.lead,
      url: `${SITE_URL}${featurePath(feature.id)}`,
      inLanguage: "ru",
      isPartOf: { "@type": "CollectionPage", url: `${SITE_URL}${FEATURES_PATH}` },
    });

    const faqs = byType(html, "FAQPage");
    if (feature.faq.length) {
      expect(faqs).toHaveLength(1);
      const entities = faqs[0]?.mainEntity as {
        name: string;
        acceptedAnswer?: { text?: string };
      }[];
      expect(entities.map((q) => q.name)).toEqual(feature.faq.map((q) => q.question));
      expect(entities.map((q) => q.acceptedAnswer?.text)).toEqual(
        feature.faq.map((q) => htmlToText(q.answer)),
      );
    } else {
      expect(faqs).toHaveLength(0);
    }
  });

  it("«Другие возможности» — 6 ссылок на соседей и ссылка на хаб", () => {
    const more = hrefs(section(html, "more"))
      .map((href) => resolve(href, featurePath(feature.id)))
      .filter((url) => url !== `${SITE_URL}${FEATURES_PATH}`);
    expect(more).toHaveLength(6);
    expect(more).toEqual(moreFeatures(feature).map((f) => `${SITE_URL}${featurePath(f.id)}`));
    expect(more).not.toContain(`${SITE_URL}${featurePath(feature.id)}`);
    expect(hrefs(section(html, "more"))).toContain("../");
  });
});

describe("хаб /features/", () => {
  const cards = [...hub.matchAll(/<a class="scn-card" href="([^"]+)">([\s\S]*?)<\/a>/g)].map(
    (m) => ({
      url: resolve(m[1] ?? "", FEATURES_PATH),
      title: htmlToText(m[2]?.match(/<span class="scn-card-t">([\s\S]*?)<\/span>/)?.[1] ?? ""),
    }),
  );

  it("показывает все 4 категории и ссылается на все 12 возможностей ровно по разу", () => {
    for (const cat of FEATURE_CATEGORIES) {
      expect(hub).toContain(`id="cat-${cat.id}"`);
    }
    expect(cards).toHaveLength(FEATURES.length);
    expect(new Set(cards.map((c) => c.url)).size).toBe(FEATURES.length);
    expect(cards.map((c) => c.url).sort()).toEqual(
      FEATURES.map((f) => `${SITE_URL}${featurePath(f.id)}`).sort(),
    );
  });

  it("CollectionPage ItemList и BreadcrumbList повторяют видимое", () => {
    const [collection] = byType(hub, "CollectionPage");
    const list = (
      collection?.mainEntity as { itemListElement: { name: string; url: string; position: number }[] }
    ).itemListElement;

    expect(list.map((i) => i.url)).toEqual(cards.map((c) => c.url));
    expect(list.map((i) => i.name)).toEqual(cards.map((c) => c.title));
    expect(list.map((i) => i.position)).toEqual(list.map((_, i) => i + 1));
    expect(byType(hub, "BreadcrumbList")[0]?.itemListElement).toEqual([
      { "@type": "ListItem", position: 1, name: "Домофон в Home Assistant", item: SITE_URL },
      { "@type": "ListItem", position: 2, name: "Возможности", item: `${SITE_URL}${FEATURES_PATH}` },
    ]);
  });
});

describe("единая сетка #features на посадочных страницах", () => {
  const landings: { file: string; path: string; operator: FeatureOperator; base: string }[] = [
    { file: "index.html", path: "", operator: "home", base: "./features/" },
    { file: "domru/index.html", path: "domru/", operator: "domru", base: "../features/" },
    {
      file: "elektronny-gorod/index.html",
      path: "elektronny-gorod/",
      operator: "eg",
      base: "../features/",
    },
  ];

  it.each(landings)(
    "$file: те же 12 возможностей в том же порядке, без вложенных <a>",
    async ({ file, path, operator, base }) => {
      const html = await renderPage(readSite(file));
      const featSection = section(html, "features");
      const cards = [...featSection.matchAll(/<a class="feat feat-link" href="([^"]+)">([\s\S]*?)<\/a>/g)];

      expect(html).not.toContain("eg:features-grid");
      expect(cards).toHaveLength(FEATURES.length);
      expect(cards.map((m) => m[1])).toEqual(FEATURES.map((f) => `${base}${f.id}/`));
      expect(cards.map((m) => resolve(m[1] ?? "", path))).toEqual(
        FEATURES.map((f) => `${SITE_URL}${featurePath(f.id)}`),
      );

      cards.forEach((m, i) => {
        const body = m[2] ?? "";
        const feature = FEATURES[i]!;
        // Вложенный <a> внутри <a class="feat-link"> сломал бы вёрстку и навигацию.
        expect(body).not.toMatch(/<a\b/);
        expect(htmlToText(body.match(/<h3>([\s\S]*?)<\/h3>/)?.[1] ?? "")).toBe(feature.title);
        expect(htmlToText(body.match(/<p>([\s\S]*?)<\/p>/)?.[1] ?? "")).toBe(
          featureCardSummary(feature, operator),
        );
      });

      expect(hrefs(featSection).map((h) => resolve(h, path))).toContain(
        `${SITE_URL}${FEATURES_PATH}`,
      );
    },
  );

  it("метка без data-features или data-operator роняет сборку", () => {
    expect(() =>
      renderFeaturesGrid('<div class="feat-cols"><!-- eg:features-grid --></div>'),
    ).toThrow(/data-features/);
    expect(() =>
      renderFeaturesGrid(
        '<div class="feat-cols" data-features="./features/" data-operator="unknown"><!-- eg:features-grid --></div>',
      ),
    ).toThrow(/data-operator/);
  });
});

describe("sitemap.xml и llms.txt включают все возможности", () => {
  it("sitemap.xml и llms.txt содержат хаб и все 12 страниц", () => {
    const files: Record<string, string> = {};
    const hook = seo().generateBundle as unknown as (this: unknown) => void;
    hook.call({
      emitFile: (f: { fileName: string; source: string }) => {
        files[f.fileName] = f.source;
      },
    });

    const sitemap = files["sitemap.xml"] ?? "";
    const llms = files["llms.txt"] ?? "";

    expect(sitemap).toContain(`<loc>${SITE_URL}${FEATURES_PATH}</loc>`);
    expect(llms).toContain(`(${SITE_URL}${FEATURES_PATH})`);
    for (const feature of FEATURES) {
      const url = `${SITE_URL}${featurePath(feature.id)}`;
      expect(sitemap).toContain(`<loc>${url}</loc>`);
      expect(llms).toContain(`](${url})`);
    }
    expect(llms).not.toMatch(/%[A-Z][A-Z0-9_]*%/);
  });
});
