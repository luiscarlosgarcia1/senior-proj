/* Water in the news: find stories. Filters (a rail on a wide screen, a sheet on a phone) narrow the story list, the
 * bars above it and the other tabs. The list shows every story that matches, or one month (or year) from its tab. The
 * filters live in the page's address, so a view can be shared and Back steps through it. Every count comes from the
 * server, over the whole archive. Data: /api/v1/news/explore and /api/v1/news/patterns. */

import { getJson, isAbort } from "./api.js";
import { MONTHS, baseLayout, capitalized, drawChart, token } from "./charts.js";
import { t } from "./i18n.js";
import { day } from "./panels/format.js";

const PAGE = 25;
const TABS = ["stories", "places", "water", "coverage"];
const LISTS = { year: null, topic: ["flood", "rain", "storm", "drought", "water_system", "water"], kind: ["news", "official"], outlet: null, lang: ["en", "es"] };
const FLAGS = ["excerpt", "hide_rebuilt"];
const FOLD_AT = 7; // a longer group shows its first few options, and any that are ticked, until "Show all"
const FOLD_TO = 5;
const YEARS_BY_MONTH = 3; // with more years than this (or none picked) the bars and tabs are years
const TYPING_PAUSE = 300;

const noFilters = () => ({ q: "", year: [], topic: [], kind: [], outlet: [], lang: [], excerpt: false, hide_rebuilt: false });
const copy = (filters) => ({ ...filters, ...Object.fromEntries(Object.keys(LISTS).map((key) => [key, [...filters[key]]])) });
const monthName = (key) => `${MONTHS[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`;
const isPicked = (filters, key) => (Array.isArray(filters[key]) ? filters[key].length > 0 : Boolean(filters[key]));
const without = (filters, key) => ({ ...copy(filters), [key]: noFilters()[key] });

/** The filters and tab a page address asks for, with anything malformed dropped. */
export function readAddress(search) {
  const params = new URLSearchParams(search);
  const filters = noFilters();
  filters.q = (params.get("q") || "").slice(0, 200);
  for (const [key, allowed] of Object.entries(LISTS)) {
    const good = (value) => (allowed ? allowed.includes(value) : key === "year" ? /^(199\d|20\d\d)$/.test(value) : value && value.length <= 200);
    filters[key] = [...new Set(params.getAll(key).filter(good))];
  }
  for (const key of FLAGS) filters[key] = params.get(key) === "1";
  const period = params.get("period") || "";
  return {
    filters,
    tab: TABS.includes(params.get("tab")) ? params.get("tab") : "stories",
    period: /^(199\d|20\d\d)(-(0[1-9]|1[0-2]))?$/.test(period) ? period : "",
  };
}

/** The address of a view. With no filters the tab is always named, so "everything" differs from a first visit. */
export function writeAddress(filters, tab, period = "") {
  const params = new URLSearchParams();
  if (filters.q) params.set("q", filters.q);
  for (const key of Object.keys(LISTS)) filters[key].forEach((value) => params.append(key, value));
  for (const key of FLAGS) if (filters[key]) params.set(key, "1");
  if (tab !== "stories" || !params.size) params.set("tab", tab);
  if (period) params.set("period", period);
  return `?${params}`;
}

const request = (filters) => ({ ...filters, excerpt: filters.excerpt || null, hide_rebuilt: filters.hide_rebuilt || null });

document.addEventListener("alpine:init", () => {
  const Alpine = window.Alpine;
  let typing = null; // the pause before a search runs
  let patternsFor = null; // the filters the patterns were loaded for
  let asked = 0; // the latest list request; an answer to an older one is dropped
  let sheetAsked = 0;

  Alpine.data("newsPage", () => ({
    filters: noFilters(), tab: "stories", stories: [], total: 0, options: {}, monthCounts: [], dropTotals: {},
    period: "", periodTotal: 0, page: 0, loading: true, failed: false,
    patterns: null, patternsState: "loading",
    draft: null, sheetOptions: {}, sheetTotal: null, openGroups: { year: true, topic: true }, allShown: {},

    async init() {
      window.addEventListener("rgv:theme", () => this.draw());
      window.addEventListener("popstate", () => {
        clearTimeout(typing);
        Object.assign(this, readAddress(location.search), { page: 0 });
        this.load();
      });
      if (location.search) Object.assign(this, readAddress(location.search));
      else await this.startAtTheLatestYear();
      this.load();
    },
    /** A first visit starts at the newest year with stories (the chip shows it, and one click clears it). */
    async startAtTheLatestYear() {
      try {
        const body = await getJson("news/explore", { limit: 0 });
        const year = body.options.year[0]?.value;
        if (year) this.filters = { ...noFilters(), year: [year] };
        history.replaceState(null, "", writeAddress(this.filters, this.tab));
      } catch (error) {
        console.warn("news archive unavailable", error); // load() tries again and says so
      }
    },

    // ---- loading
    async load() {
      const mine = ++asked;
      this.loading = true;
      this.failed = false;
      if (this.tab !== "stories") this.loadPatterns();
      try {
        const body = await getJson("news/explore", {
          ...request(this.filters), group: this.period ? (this.byMonth ? "month" : "year") : null, period: this.period, limit: PAGE, offset: this.page * PAGE,
        });
        if (mine !== asked) return;
        this.stories = body.stories;
        this.total = body.total;
        this.period = body.period || "";
        this.periodTotal = body.period_total;
        this.options = body.options;
        this.monthCounts = body.months;
        this.dropTotals = body.without;
        this.loading = false;
        this.$nextTick(() => {
          this.draw();
          this.showPickedTab();
        });
      } catch (error) {
        if (isAbort(error) || mine !== asked) return;
        console.warn("news stories unavailable", error);
        this.stories = [];
        this.total = 0;
        this.loading = false;
        this.failed = true;
      }
    },
    async loadPatterns() {
      const key = JSON.stringify(this.filters);
      if (patternsFor === key && this.patternsState === "ready") return;
      patternsFor = key;
      this.patternsState = "loading";
      try {
        const body = await getJson("news/patterns", request(this.filters));
        if (patternsFor !== key) return;
        this.patterns = body;
        this.patternsState = "ready";
      } catch (error) {
        if (isAbort(error) || patternsFor !== key) return;
        console.warn("news patterns unavailable", error);
        this.patternsState = "failed";
      }
    },
    retry() {
      patternsFor = null;
      this.load();
    },

    // ---- changing the filters
    /** Take up `filters`: into the address (a new step for Back, unless `replace`) and reload. */
    commit(filters, replace = false) {
      clearTimeout(typing);
      this.filters = filters;
      this.period = ""; // all of the new set
      this.page = 0;
      const address = writeAddress(filters, this.tab);
      if (replace) history.replaceState(null, "", address);
      else history.pushState(null, "", address);
      this.load();
    },
    flipped(from, group, value) {
      const filters = copy(from);
      if (group === "show") filters[value] = !filters[value];
      else filters[group] = filters[group].includes(value) ? filters[group].filter((v) => v !== value) : [...filters[group], value];
      return filters;
    },
    toggle(group, value) {
      if (this.draft) {
        this.draft = this.flipped(this.draft, group, value);
        this.countSheet();
      } else this.commit(this.flipped(this.filters, group, value));
    },
    typed(event) {
      const started = typing !== null;
      const filters = { ...copy(this.filters), q: event.target.value };
      this.filters = filters;
      clearTimeout(typing);
      typing = setTimeout(() => {
        this.commit(copy(this.filters), started && Boolean(new URLSearchParams(location.search).get("q")));
        typing = null;
      }, TYPING_PAUSE);
    },
    clearAll() {
      this.commit(noFilters());
    },
    dropChip(chip) {
      if (chip.value === null) this.commit(without(this.filters, chip.group));
      else this.commit(this.flipped(this.filters, chip.group, chip.value));
    },

    // ---- the tabs
    showTab(tab) {
      if (tab === this.tab) return;
      this.tab = tab;
      history.pushState(null, "", writeAddress(this.filters, tab, tab === "stories" ? this.period : ""));
      if (tab === "stories") this.$nextTick(() => this.draw());
      else this.loadPatterns();
    },
    stepTab(step) {
      this.showTab(TABS[(TABS.indexOf(this.tab) + step + TABS.length) % TABS.length]);
      this.$nextTick(() => document.getElementById(`tab-${this.tab}`).focus());
    },
    tabClass(tab) {
      return tab === this.tab ? "border-brand font-medium text-ink" : "border-transparent text-muted hover:text-ink";
    },

    // ---- the phone's sheet: a draft that only "Show" takes up
    openSheet() {
      this.draft = copy(this.filters);
      this.sheetOptions = this.options;
      this.sheetTotal = this.loading ? null : this.total;
      this.$refs.sheet.showModal();
      this.countSheet();
    },
    async countSheet() {
      const mine = ++sheetAsked;
      this.sheetTotal = null;
      try {
        const body = await getJson("news/explore", { ...request(this.draft), limit: 0 }, { cancelPrevious: false });
        if (mine !== sheetAsked || !this.draft) return;
        this.sheetOptions = body.options;
        this.sheetTotal = body.total;
      } catch (error) {
        console.warn("news counts unavailable", error);
      }
    },
    clearSheet() {
      this.draft = noFilters();
      this.countSheet();
    },
    applySheet() {
      const filters = this.draft;
      this.draft = null;
      this.$refs.sheet.close();
      if (filters) this.commit(filters);
    },
    closeSheet() {
      this.$refs.sheet.close(); // its close event discards the draft
    },
    discardSheet() {
      this.draft = null;
    },
    get sheetLabel() {
      return this.sheetTotal === null ? t("news.find.show_some") : t("news.find.show_n", { n: this.sheetTotal.toLocaleString() });
    },
    groupOpen(id) {
      return Boolean(this.openGroups[id]);
    },
    toggleGroup(id) {
      this.openGroups[id] = !this.openGroups[id];
    },
    toggleAll(id) {
      this.allShown[id] = !this.allShown[id];
    },

    // ---- the filter groups
    optionLabel(group, value) {
      if (group === "topic") return this.topicLabel(value);
      return group === "year" || group === "outlet" ? value : t(`news.find.${group}.${value}`);
    },
    groupsOf(filters, options) {
      return Object.entries(options).map(([id, listed]) => {
        const ticked = (value) => (id === "show" ? filters[value] : filters[id].includes(value));
        const all = listed.map((o) => ({ value: o.value, label: this.optionLabel(id, o.value), count: o.count.toLocaleString(), checked: ticked(o.value) }));
        const foldable = all.length > FOLD_AT;
        const showingAll = Boolean(this.allShown[id]);
        const picked = all.filter((o) => o.checked).length;
        return {
          id, label: t(`news.find.group.${id}`), foldable, showingAll,
          picked: picked ? `· ${picked}` : "",
          options: foldable && !showingAll ? all.filter((o, i) => i < FOLD_TO || o.checked) : all,
          allLabel: showingAll ? t("news.find.show_fewer") : t("news.find.show_all", { n: all.length }),
        };
      });
    },
    get groups() {
      return this.groupsOf(this.filters, this.options);
    },
    get sheetGroups() {
      const order = ["year", "topic"]; // the two a phone opens first
      const groups = this.groupsOf(this.draft || this.filters, this.sheetOptions);
      return [...order.map((id) => groups.find((g) => g.id === id)).filter(Boolean), ...groups.filter((g) => !order.includes(g.id))];
    },
    /** One removable chip for every value in force. */
    get chips() {
      const chips = [];
      const add = (group, value, label) => chips.push({ key: `${group}:${value}`, group, value, label, remove: t("news.find.remove", { label }) });
      if (this.filters.q) add("q", null, `“${this.filters.q}”`);
      for (const key of Object.keys(LISTS)) for (const value of this.filters[key]) add(key, value, this.optionLabel(key, value));
      for (const key of FLAGS) if (this.filters[key]) add("show", key, t(`news.find.show.${key}`));
      return chips;
    },
    get anyFilter() {
      return this.chips.length > 0;
    },
    get filtersLabel() {
      const n = this.chips.filter((chip) => chip.group !== "q").length;
      return n ? t("news.find.filters_n", { n }) : t("news.find.filters");
    },

    // ---- when nothing matches: say what was asked, and offer to drop the filter that shows most without it
    get empty() {
      return !this.loading && !this.failed && this.total === 0;
    },
    get emptyNote() {
      return this.anyFilter ? t("news.find.empty_note", { filters: this.chips.map((chip) => chip.label).join(", ") }) : t("news.find.empty_archive");
    },
    get suggestion() {
      const best = Object.entries(this.dropTotals).sort((a, b) => b[1] - a[1])[0];
      return best && best[1] ? best[0] : null;
    },
    get suggestionLabel() {
      if (!this.suggestion) return "";
      const name = FLAGS.includes(this.suggestion) ? t(`news.find.show.${this.suggestion}`) : t(`news.find.drop.${this.suggestion}`);
      return t("news.find.clear_one", { name });
    },
    dropSuggestion() {
      if (this.suggestion) this.commit(without(this.filters, this.suggestion));
    },

    // ---- the stories
    /** The tabs: all of them, then every period that has stories. Months run January first and carry no count (beside
     * a month's name a number reads as a date); years run newest first. */
    get periods() {
      const tabs = this.bars.filter((bar) => bar.stories).map((bar) => ({
        key: bar.key, id: `period-${bar.key}`, count: this.byMonth ? "" : bar.stories.toLocaleString(),
        label: this.filters.year.length === 1 ? bar.label.slice(0, 3) : bar.label,
      }));
      if (!this.byMonth) tabs.reverse();
      const all = t(this.byMonth ? "news.find.all_months" : "news.find.all_years");
      return [{ key: "", id: "period-all", label: all, count: "" }, ...tabs];
    },
    get periodsLabel() {
      return t(this.byMonth ? "news.find.periods_months" : "news.find.periods_years");
    },
    periodClass(key) {
      return key === this.period ? "border-brand font-medium text-ink" : "border-transparent text-muted hover:text-ink";
    },
    showPeriod(key) {
      if (key === this.period) return;
      this.period = key;
      this.page = 0;
      history.pushState(null, "", writeAddress(this.filters, this.tab, key));
      this.load();
    },
    stepPeriod(step) {
      const keys = this.periods.map((p) => p.key);
      const next = keys[(keys.indexOf(this.period) + step + keys.length) % keys.length];
      if (next === undefined) return; // "" is the tab for all of them
      this.showPeriod(next);
      this.$nextTick(() => document.getElementById(`period-${next || "all"}`)?.focus());
    },
    /** Bring the picked tab into the strip's view, without moving the page. */
    showPickedTab() {
      const strip = this.$root.querySelector("[data-periods]");
      const picked = document.getElementById(`period-${this.period || "all"}`);
      if (strip && picked) strip.scrollLeft = picked.offsetLeft - strip.offsetLeft - (strip.clientWidth - picked.offsetWidth) / 2;
    },
    get pages() {
      return Math.ceil(this.periodTotal / PAGE);
    },
    turn(step) {
      this.page += step;
      this.load();
      const list = this.$root.querySelector("[data-periods]");
      if (list.getBoundingClientRect().top < 0) list.scrollIntoView({ block: "start" });
    },
    storyDay(story) {
      return `${MONTHS[Number(story.published_at.slice(5, 7)) - 1]} ${Number(story.published_at.slice(8, 10))}`;
    },
    kindLabel(kind) {
      return t(`news.find.kind.${kind}`);
    },
    topicLabel(topic) {
      return t(`news.find.topic.${topic}`);
    },
    get shownLabel() {
      const first = this.page * PAGE + 1;
      return t("news.find.shown", {
        first: first.toLocaleString(), last: (first + this.stories.length - 1).toLocaleString(), total: this.periodTotal.toLocaleString(),
      });
    },
    get statusText() {
      if (this.loading) return t("news.find.loading");
      return this.failed ? t("news.find.failed") : t("news.find.status", { n: this.total.toLocaleString() });
    },

    // ---- the bars
    get byMonth() {
      return this.filters.year.length > 0 && this.filters.year.length <= YEARS_BY_MONTH;
    },
    /** [{key, label, stories}]: every month of the picked years, or every year, empty ones included. */
    get bars() {
      const counted = new Map();
      for (const m of this.monthCounts) {
        const key = this.byMonth ? m.month : m.month.slice(0, 4);
        counted.set(key, (counted.get(key) || 0) + m.stories);
      }
      const now = new Date().toISOString().slice(0, 7);
      let keys;
      if (this.byMonth) {
        keys = [...this.filters.year].sort().flatMap((year) => MONTHS.map((_, i) => `${year}-${String(i + 1).padStart(2, "0")}`)).filter((key) => key <= now);
      } else {
        const years = (this.filters.year.length ? this.filters.year : this.monthCounts.map((m) => m.month.slice(0, 4))).map(Number);
        keys = years.length ? Array.from({ length: Math.max(...years) - Math.min(...years) + 1 }, (_, i) => String(Math.min(...years) + i)) : [];
      }
      return keys.map((key) => ({ key, label: this.byMonth ? monthName(key) : key, stories: counted.get(key) || 0 }));
    },
    get barsTitle() {
      return t(this.byMonth ? "news.find.bars_months" : "news.find.bars_years");
    },
    draw() {
      const element = this.$root.querySelector("[data-bars]");
      if (!element || !window.Plotly || this.tab !== "stories" || !element.offsetParent) return;
      const bars = this.bars;
      const oneYear = this.byMonth && this.filters.year.length === 1;
      const letters = element.clientWidth < 480;
      const tick = (bar) => (oneYear ? MONTHS[Number(bar.key.slice(5)) - 1].slice(0, letters ? 1 : 3) : bar.label);
      const faded = (bar) => this.period !== "" && bar.key !== this.period;
      drawChart(element, [{
        type: "bar", x: bars.map((b) => b.key), y: bars.map((b) => b.stories), customdata: bars.map((b) => b.label),
        marker: { color: token("--c-photos"), opacity: bars.map((b) => (faded(b) ? 0.35 : 1)) },
        hovertemplate: "%{customdata} · %{y}<extra></extra>",
      }], {
        ...baseLayout(92, { l: 2, r: 2, t: 6, b: 20 }),
        bargap: 0.07,
        dragmode: false,
        xaxis: { type: "category", fixedrange: true, showgrid: false, zeroline: false, tickangle: 0,
                 ...(oneYear ? { tickvals: bars.map((b) => b.key), ticktext: bars.map(tick) } : { nticks: letters ? 5 : 12, tickvals: undefined }),
                 ...(!oneYear && this.byMonth ? { tickvals: bars.filter((b) => /-(01|07)$/.test(b.key)).map((b) => b.key), ticktext: bars.filter((b) => /-(01|07)$/.test(b.key)).map(tick) } : {}) },
        yaxis: { visible: false, fixedrange: true, rangemode: "tozero" },
      });
      if (element.dataset.wired) return;
      element.dataset.wired = "1";
      element.on("plotly_click", (event) => {
        if (!window.matchMedia("(min-width: 64rem)").matches) return; // too narrow to tap: the tabs do it
        this.showPeriod(String(event.points[0].x));
      });
    },

    // ---- the patterns
    get places() {
      return this.patterns?.places || [];
    },
    get towns() {
      return this.patterns?.water_systems || [];
    },
    get coverage() {
      return this.patterns?.coverage || [];
    },
    get coverageTitle() {
      const since = this.patterns?.coverage_since;
      return since ? t("news.find.coverage_since", { since }) : t("news.find.coverage");
    },
    dayName(iso) {
      return day(iso);
    },
    spanLabel(row) {
      return t("news.find.span", { first: day(row.first), last: day(row.last) });
    },
    storiesLabel(n) {
      return t("news.find.n_stories", { n });
    },
    countyName(slug) {
      return slug ? capitalized(slug) : "—";
    },
    number(value) {
      return value === null || value === undefined ? "—" : value.toLocaleString();
    },
  }));
});
