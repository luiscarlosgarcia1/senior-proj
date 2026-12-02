# What each page does

The README's short tour, in full. Back to the [README](../README.md).

## Trends over time

`/trends` draws the database's time series on one year axis, for the four
counties together or one at a time, and for all of a county's rain gauges or a
single gauge:

- **Rain.** Yearly rain, the wettest day of the year, days over 2 inches, and
  monthly rain. A gauge-year counts only if the gauge reported at least 330
  days, and a gauge-month only if it reported at least 25; a pale bar marks a
  year with too many days missing, and an incomplete month is left blank, not
  drawn as dry.
- **Flood events** per year from NOAA, stacked by type (1996 on).
- **Flood reports** per year to NWS Brownsville, stacked by kind (2005 on).
- **News stories** per year from the news archive (a few dozen a year before 2016, hundreds a year after).

Each chart can be viewed as a table. Flood insurance claims and policies stay
on `/claims`, which `/trends` links to.

## Water in the news

`/news` finds stories in the whole archive. Filters (a rail on a wide screen, a sheet on a phone): headline search,
year, topic, kind, outlet, headline language, only stories with excerpts, and hiding headlines rebuilt from the web
address. Values within a filter are alternatives; different filters all apply. The count beside an option is how many
stories it would show with the other filters kept, counted by the server over the whole archive.

- **Stories**, newest first, 25 to a page, under bars of the whole filtered set. The first tab shows all of them; after it
  come the months, January first (the years, newest first, when no year or more than three are picked), each a tab. A
  first visit starts at the newest year. A rebuilt headline is labeled, and the other outlets that told the same story are linked.
- **Places named** and **Water-service problems** in the filtered stories.
- **Coverage by county**: the filtered stories that name each county, beside its claims and NWS reports. Those two follow
  the years picked, the only filter they share; with none picked all three are counted from 2017. A story about the whole
  Valley names no county, so it is not credited to any.

The filters live in the page's address, so a view can be shared and Back steps through it. Counts are of what the outlets
published, not of what happened.


## Using the map

The front page, `/`, is a short landing page: what the project compares, which counties it covers, a notice about its limits and links in. It needs no database. The map itself is at `/map`; an older shared link, the front page plus a `#county=...` address, is sent on to `/map` with its view intact.

- **Layers.** The left panel groups the layers: flood hazard, drainage and flood
  works, evidence of flooding, projects. Tick a layer to draw it; a group's own
  checkbox turns the whole group on or off and shows a dash when only some of
  it is on. The round "i" opens the layer's source card: what it is, who
  publishes it, how old it is, and what it should not be used for.
- **Severity colors.** Every hazard layer is colored by relative severity:
  red for severe, orange for moderate, blue for light, gray where the source
  gives no class. Each source's own zones are mapped to these three classes.
- **Dams.** Dams are their own row under drainage and flood works: the State
  Flood Plan's dams plus named dams it lacks that OpenStreetMap has.
- **Sub-options.** Some rows have options underneath while they are on: TWDB's
  modeled flood extent splits into the 1% and 0.2% annual-chance areas, and
  Hidalgo's flood photos into "photos you can open" and "photo locations only".
- **Popups.** Click anything on the map for its details. A Hidalgo flood photo
  shows the district's picture; a FEMA photo town (a large pink dot) opens a
  gallery of FEMA's photos of flooding there, placed at the town the caption
  names. The selected feature gets an orange ring.
- **Live alerts.** Current NWS warnings and advisories, TxDOT road closures and
  Hidalgo County notices, at the top of the right panel and counted in the header.
- **Flood events.** NOAA's flood events, filtered by type or year. Picking one
  flies to it and shows the rain at the nearest gauges that day (or the full
  day-before-to-day-after table), with local news and NWS reports from the same days.
  Picking the selected event again clears it.
- **Rainfall records, local reports, news stories, data sources.** The rest of
  the right panel: the wettest single days at the gauges, curated news and
  government reports, water-related news stories and official announcements from Valley
  publishers (each linked to the publisher or, for the old sites, to the archived copy), and every dataset behind the map with the
  date it was downloaded and the date the database was built.
- **News stories.** A picked event also lists news stories for its county from
  the day before it began to three days after it ended. Nothing links a story
  to one NOAA event, so this is a match on county and date only, and the panel
  says so. Stories are not verified conditions. A headline rebuilt from the web address is labeled,
  and other outlets that told the same story are linked under it.
- **County.** The county selector fits the map to that county and narrows the
  events, rainfall records, reports and alerts to it.
- **Basemap labels.** Town, road and place names show on the US side only;
  labels across the Rio Grande in Mexico are hidden. Water names stay.
- **Address search.** Type an address, or press `/`, to fly there.
- **Light and dark.** The page opens in light mode; the "Dark" checkbox in the
  header turns dark on, and the choice is remembered in that browser.
- **Phones.** Below tablet width the map, the layers and the events are three
  views, switched from the bar at the bottom.
- **Sharing.** The page address holds the county, the layers and sub-options
  that are on, the selected event and the map view, so a copied link opens
  exactly what you see.

## Claims & rainfall by year

`/claims` shows the four counties together or one at a time, 1978 to the last
full year:

- tiles for total claims, dollars paid, the worst year and its storm, and how
  closely claims follow a year's wettest day and its total rain (they follow
  the wettest day more);
- three column charts sharing the year axis: claims (or dollars paid, or claims
  per 1,000 policies), yearly rain, and the wettest day of the year. Hovering a
  year shows it in all three and highlights it in the table; each chart can be
  viewed as a table;
- a year-by-year table with claims, payments, the claims rate, rain, the
  wettest day and the storm FEMA named.

Rain is the average of the gauges that reported on at least 330 days of the
year. Dollars are as paid, not adjusted for inflation. Policy counts start in 2009.
