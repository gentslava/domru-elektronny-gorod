import type { IconName } from "../lib/icons";

export type FeatureOperator = "home" | "domru" | "eg";
export type FeatureCategory = "calls" | "cameras" | "control" | "account";

export interface FeatureStep {
  title: string;
  text: string;
  path?: string;
}

export interface FeatureFaqItem {
  question: string;
  answer: string;
}

export interface FeatureVisual {
  caption: string;
  html: string;
}

export interface FeatureEntry {
  id: string;
  title: string;
  seo: string;
  icon: IconName;
  color: "var(--accent)" | "var(--success)" | "var(--warn)" | "var(--ink-2)";
  category: FeatureCategory;
  cardSummary: string;
  cardSummaryByOperator?: Partial<Record<FeatureOperator, string>>;
  lead: string;
  whereInHa: {
    menuPath: string;
    summary: string;
    items: string[];
  };
  visual: FeatureVisual;
  steps: FeatureStep[];
  goodToKnow: string[];
  exampleCode?: {
    title: string;
    note: string;
    yaml: string;
  };
  relatedScenarios: string[];
  faq: FeatureFaqItem[];
}
