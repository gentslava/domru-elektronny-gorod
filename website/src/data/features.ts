// Реестр всех 12 возможностей интеграции. Единый источник для плиток на
// главной и страницах операторов, хаба /features/, 12 отдельных страниц
// /features/<id>/, sitemap.xml и llms.txt.
import type { FeatureCategory, FeatureEntry, FeatureOperator } from "./feature-types";
import { FEATURES_PART_1 } from "./features-part1";
import { FEATURES_PART_2 } from "./features-part2";

export type {
  FeatureCategory,
  FeatureEntry,
  FeatureFaqItem,
  FeatureOperator,
  FeatureStep,
  FeatureVisual,
} from "./feature-types";

export interface FeatureCategoryMeta {
  id: FeatureCategory;
  title: string;
  lead: string;
}

export const FEATURE_CATEGORIES: readonly FeatureCategoryMeta[] = [
  {
    id: "calls",
    title: "Звонки и уведомления",
    lead: "Мгновенный звонок в Home Assistant, разговор с гостем, объявление на Яндекс Станции и лента вызовов.",
  },
  {
    id: "cameras",
    title: "Камеры и архив",
    lead: "Видео с подъезда, двора и соседних подъездов, записи движения и постоянные RTSP-потоки для Frigate.",
  },
  {
    id: "control",
    title: "Управление и тишина",
    lead: "Открытие подъезда и калиток и отключение звонков на ночь или по расписанию.",
  },
  {
    id: "account",
    title: "Адреса, баланс и гости",
    lead: "Несколько договоров в одном доме, контроль оплаты и приглашения для родственников.",
  },
];

export const FEATURES: readonly FeatureEntry[] = [
  ...FEATURES_PART_1,
  ...FEATURES_PART_2,
];

/** Короткое описание возможности для плитки на главной или странице оператора. */
export function featureCardSummary(
  feature: FeatureEntry,
  operator: FeatureOperator,
): string {
  return feature.cardSummaryByOperator?.[operator] ?? feature.cardSummary;
}
