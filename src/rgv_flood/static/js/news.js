/* A source-first view of the water-news archive. The selected publisher owns the main reading pane. */

import { getJson, isAbort } from "./api.js";
import { sum } from "./charts.js";
import { t } from "./i18n.js";
import { day } from "./panels/format.js";

const PAGE = 50; // stories read at a time

function initials(name) {
  const known = {
    "KRGV Channel 5 News": "C5",
  };
  if (known[name]) return known[name];
  if (name.startsWith("ValleyCentral")) return "VC";
  return name.split(/\s+/).filter((word) => /[A-Za-z]/.test(word)).slice(0, 2).map((word) => word[0]).join("").toUpperCase();
}

document.addEventListener("alpine:init", () => {
  const Alpine = window.Alpine;
  Alpine.data("newsPage", () => ({
    directory: [], stories: [], activeOutlet: "", activeTopic: "", loading: true, loadingMore: false,
    init() { Alpine.effect(() => this.load(Alpine.store("app").county)); },
    async load(county) {
      this.loading = true;
      this.activeTopic = "";
      try {
        this.directory = await getJson("news/outlets", { county: county || null });
        if (!this.outlets.some((outlet) => outlet.name === this.activeOutlet)) this.activeOutlet = this.outlets[0]?.name || "";
        await this.readOutlet();
      } catch (error) {
        if (isAbort(error)) return;
        console.warn("news archive unavailable", error);
        this.directory = [];
        this.stories = [];
        this.activeOutlet = "";
        this.loading = false;
      }
    },
    /** One page of the selected outlet's stories, after the first `offset`. */
    page(offset) {
      return getJson("news", {
        county: Alpine.store("app").county || null, publisher: this.activeOutlet, topic: this.activeTopic || null,
        limit: PAGE, offset,
      });
    },
    /** The selected outlet's newest stories, replacing what is shown. */
    async readOutlet() {
      if (!this.activeOutlet) {
        this.stories = [];
        this.loading = false;
        return;
      }
      this.loading = true;
      this.loadingMore = false; // a page still on its way belongs to the old selection, and is cancelled
      try {
        this.stories = await this.page(0);
        this.loading = false;
      } catch (error) {
        if (isAbort(error)) return; // a newer selection is loading
        console.warn("news stories unavailable", error);
        this.stories = [];
        this.loading = false;
      }
    },
    async showMore() {
      if (this.loadingMore || this.loading) return;
      this.loadingMore = true;
      try {
        this.stories = [...this.stories, ...(await this.page(this.stories.length))];
        this.loadingMore = false;
      } catch (error) {
        if (isAbort(error)) return;
        console.warn("more news stories unavailable", error);
        this.loadingMore = false;
      }
    },
    get outlets() {
      return this.directory.map((outlet) => ({ ...outlet, name: outlet.publisher, initials: initials(outlet.publisher) }));
    },
    get active() { return this.outlets.find((outlet) => outlet.name === this.activeOutlet); },
    get outletTopics() { return Object.keys(this.active?.topics || {}); },
    get selectedTotal() { return this.activeTopic ? this.active?.topics[this.activeTopic] || 0 : this.active?.stories || 0; },
    get hasMore() { return this.stories.length < this.selectedTotal; },
    get shownLabel() {
      return t("news.atlas.shown", { shown: this.stories.length.toLocaleString(), total: this.selectedTotal.toLocaleString() });
    },
    get rebuiltNote() {
      const rebuilt = this.active?.rebuilt_headlines || 0;
      return rebuilt ? t("news.atlas.rebuilt_note", { rebuilt: rebuilt.toLocaleString(), stories: this.active.stories.toLocaleString() }) : "";
    },
    get activeInitials() { return this.active?.initials || "—"; },
    get activeSummary() { return this.active ? t("news.atlas.active_summary", { stories: this.active.stories.toLocaleString() }) : ""; },
    get outletProfile() { return this.active ? t("news.atlas.profile_copy", { stories: this.active.stories.toLocaleString(), outlet: this.active.name }) : ""; },
    get archiveSpan() { return this.active ? `${day(this.active.first)} – ${day(this.active.last)}` : "—"; },
    get profileTopics() { return this.outletTopics.map((topic) => this.topicLabel(topic)).join(", "); },
    get notablePlaces() { return this.active?.towns || []; },
    get archiveLabel() {
      return this.directory.length ? t("news.atlas.archive_summary", { stories: sum(this.directory.map((o) => o.stories)).toLocaleString() }) : "";
    },
    get outletCountLabel() { return this.outlets.length ? t("news.atlas.outlet_count", { outlets: this.outlets.length }) : ""; },
    selectOutlet(name) {
      this.activeOutlet = name;
      this.activeTopic = "";
      this.readOutlet();
    },
    toggleTopic(topic) {
      this.activeTopic = this.activeTopic === topic ? "" : topic;
      this.readOutlet();
    },
    outletClass(name) { return name === this.activeOutlet ? "border-brand ring-1 ring-brand/25" : "border-line"; },
    topicClass(topic) { return topic === this.activeTopic ? "border-brand bg-brand text-white" : "border-line bg-bg text-muted hover:border-brand/60"; },
    outletSummary(outlet) { return t("news.atlas.outlet_summary", { stories: outlet.stories.toLocaleString(), date: day(outlet.last) }); },
    storyDate(story) { return day(story.published_at); },
    topicLabel(topic) { return t(`news.atlas.topic.${topic}`); },
  }));
});
