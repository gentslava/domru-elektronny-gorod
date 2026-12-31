// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";

import { EgEventHistoryCard } from "../src/eg-event-history-card.js";

describe("eg-event-history-card", () => {
  let card: EgEventHistoryCard | undefined;

  afterEach(() => {
    card?.remove();
    card = undefined;
  });

  it("accepts its own stub config, fetches page 0 via WS and renders returned events", async () => {
    const stub = EgEventHistoryCard.getStubConfig();
    const entityId = stub.entities[0]!;
    const callWS = vi.fn().mockResolvedValue({
      entity_id: entityId,
      source_name: "Дом",
      page: 0,
      last: true,
      events: [
        {
          event_id: "e1",
          event_type: "call_missed",
          occurred_at: 1770033600,
          place_id: "1",
          source_id: "2",
          source_name: "Подъезд 1",
        },
      ],
    });

    card = document.createElement("eg-event-history-card") as EgEventHistoryCard;
    card.setConfig(stub);
    card.hass = { states: {}, locale: { language: "ru" }, callWS };
    document.body.append(card);
    await vi.waitFor(() => expect(card?.shadowRoot?.querySelectorAll("li")).toHaveLength(1));

    expect(callWS).toHaveBeenCalledWith({
      type: "elektronny_gorod/history",
      entity_id: entityId,
      page: 0,
    });
    expect(card.shadowRoot?.querySelector("li")?.textContent).toContain("Подъезд 1");
  });

  it("shows an error alert when the history WS request fails and recovers on retry", async () => {
    const entityId = "event.account_1_place_1_event_history";
    const callWS = vi
      .fn()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({
        entity_id: entityId,
        source_name: "Home",
        page: 0,
        last: true,
        events: [
          {
            event_id: "e2",
            event_type: "call_accepted",
            occurred_at: 1770033600,
            place_id: "1",
            source_id: "2",
            source_name: "Gate 1",
          },
        ],
      });
    card = document.createElement("eg-event-history-card") as EgEventHistoryCard;
    card.setConfig({ entity: entityId });
    card.hass = { states: {}, locale: { language: "en" }, callWS };
    document.body.append(card);
    const retry = await vi.waitUntil(() =>
      card?.shadowRoot?.querySelector<HTMLButtonElement>('[role="alert"] button'),
    );
    retry.click();
    await vi.waitFor(() => expect(card?.shadowRoot?.querySelectorAll("li")).toHaveLength(1));

    expect(callWS).toHaveBeenCalledTimes(2);
    expect(card.shadowRoot?.querySelector('[role="alert"]')).toBeNull();
    expect(card.shadowRoot?.querySelector("li")?.textContent).toContain("Gate 1");
  });

  it("renders key_activated events with key-round icon, .key class, and Russian titles", async () => {
    const entityId = "event.account_1_place_1_event_history";
    const callWS = vi.fn().mockResolvedValue({
      entity_id: entityId,
      source_name: "ул. Ленина 1",
      page: 0,
      last: true,
      events: [
        {
          event_id: "k1",
          event_type: "key_activated",
          occurred_at: 1770033700,
          place_id: "1",
          key_name: "Денис",
        },
        {
          event_id: "k2",
          event_type: "key_activated",
          occurred_at: 1770033600,
          place_id: "1",
          source_id: "2",
          source_name: "Подъезд 1",
        },
      ],
    });

    card = document.createElement("eg-event-history-card") as EgEventHistoryCard;
    card.setConfig({ entity: entityId });
    card.hass = { states: {}, locale: { language: "ru" }, callWS };
    document.body.append(card);
    await vi.waitFor(() => expect(card?.shadowRoot?.querySelectorAll("li")).toHaveLength(2));

    const items = [...card.shadowRoot!.querySelectorAll("li")];
    expect(items[0]?.classList.contains("key")).toBe(true);
    expect(items[0]?.querySelector("eg-icon")?.getAttribute("name")).toBe("key-round");
    expect(items[0]?.querySelector(".event-title")?.textContent).toBe("Открытие ключом: Денис");
    expect(items[0]?.querySelector(".source")?.textContent).toBe("ул. Ленина 1");

    expect(items[1]?.classList.contains("key")).toBe(true);
    expect(items[1]?.querySelector("eg-icon")?.getAttribute("name")).toBe("key-round");
    expect(items[1]?.querySelector(".event-title")?.textContent).toBe("Открытие ключом");
    expect(items[1]?.querySelector(".source")?.textContent).toBe("Подъезд 1");
  });

  it("renders key_activated events with English titles with and without key_name", async () => {
    const entityId = "event.account_1_place_1_event_history";
    const callWS = vi.fn().mockResolvedValue({
      entity_id: entityId,
      source_name: "Home",
      page: 0,
      last: true,
      events: [
        {
          event_id: "k1",
          event_type: "key_activated",
          occurred_at: 1770033700,
          key_name: "Denis",
        },
        {
          event_id: "k2",
          event_type: "key_activated",
          occurred_at: 1770033600,
        },
      ],
    });

    card = document.createElement("eg-event-history-card") as EgEventHistoryCard;
    card.setConfig({ entity: entityId });
    card.hass = { states: {}, locale: { language: "en" }, callWS };
    document.body.append(card);
    await vi.waitFor(() => expect(card?.shadowRoot?.querySelectorAll("li")).toHaveLength(2));

    const items = [...card.shadowRoot!.querySelectorAll("li")];
    expect(items[0]?.classList.contains("key")).toBe(true);
    expect(items[0]?.querySelector("eg-icon")?.getAttribute("name")).toBe("key-round");
    expect(items[0]?.querySelector(".event-title")?.textContent).toBe("Opened with key: Denis");
    expect(items[0]?.querySelector(".source")?.textContent).toBe("Home");

    expect(items[1]?.classList.contains("key")).toBe(true);
    expect(items[1]?.querySelector("eg-icon")?.getAttribute("name")).toBe("key-round");
    expect(items[1]?.querySelector(".event-title")?.textContent).toBe("Opened with key");
  });
});
