# Hidalgo Drainage District (HCDD1) data

What the pipeline takes from the district's public ArcGIS account, and other public APIs it uses. Back to the [README](../README.md).


The mapped flooding, flood photos, drainage network and bond-project layers
come from Hidalgo County Drainage District No. 1 (<https://www.hcdd1.org>),
which publishes its data through a public ArcGIS Online account (no login or
API key). All layers are ArcGIS REST feature services under one base URL:

```
https://services7.arcgis.com/JSUhwVSJhyVkcN3Q/arcgis/rest/services
```

| Request | URL pattern |
| --- | --- |
| List every service | `<base>?f=json` |
| One service's layers | `<base>/<Service>/FeatureServer?f=json` |
| Layer fields and metadata | `<base>/<Service>/FeatureServer/<layer>?f=json` |
| Feature count | `<base>/<Service>/FeatureServer/<layer>/query?where=1=1&returnCountOnly=true&f=json` |
| Download as GeoJSON | `<base>/<Service>/FeatureServer/<layer>/query?where=1=1&outFields=*&outSR=4326&f=geojson&resultOffset=0&resultRecordCount=1000` |

Servers cap how many features one response returns, so `pipeline/public_sources.py`
asks for 1,000 at a time and advances `resultOffset` until a page comes back empty.

| Service / layer | Features | Becomes |
| --- | --- | --- |
| `Historical_Flooding_Layer` 0–3 (photos), `Hanna_Geotagged_Photos` | ~16k | Flood photos and photo locations; layers 1 and 2 (June 2019, Sept 2018) publish the image itself, about 4,850 photos |
| `Historical_Flooding_Layer` 4–9 (extents, 2008–2020) | ~1,200 | Mapped flooding |
| `HCDD1_System`, `Future_System`, `Detention_Ponds`, `Gate_Pumps_New` | ~1,750 | Drainage network |
| `2012_Bond_Program`, `2018_Bond_Program`, `2023_Bond` | ~200 | Drainage improvement projects |
| `FEMA_Hidalgo_FIRM`, `LOMR_CLOMR`, `Rain_n_Stream_Gauges`, `Ditch_Maintenance`, others | various | Downloaded for the model work |

Other public APIs the pipeline uses:

| Data | API |
| --- | --- |
| NFIP claims (v3) | `https://www.fema.gov/api/open/v3/NfipClaims` |
| NFIP policies (v2; retired by FEMA, counts kept in `data/seed/`) | `https://www.fema.gov/api/open/v2/FimaNfipPolicies` |
| Elevation (3DEP) | `https://tnmaccess.nationalmap.gov/api/v1/products` |
| Land cover / imperviousness (NLCD) | `https://www.mrlc.gov/geoserver/mrlc_download/wcs` |
| Soils (SSURGO) | `https://sdmdataaccess.sc.egov.usda.gov/tabular/post.rest` |

## HCDD1's own maps and dashboards

Found through the ArcGIS Online search API and hcdd1.org; listed as found, not
each checked to still load.

| Name | Link |
| --- | --- |
| HCDD1 Flood Web Map Application | <https://www.arcgis.com/home/item.html?id=e98554156b5e4bcd84bbe0e2d10c2764> |
| HCDD1 Flood Zone Map (Experience) | <https://experience.arcgis.com/experience/bcb86ca21dc14729bb5c1a5814ca91ad> |
| HCDD1 Master Web Map Application | <https://www.arcgis.com/home/item.html?id=43d4be942e7e4e66b35f8220da82cb89> |
| HCDD1 System Map (Experience) | <https://experience.arcgis.com/experience/73feb7978e4c4a518787e6a9dc1f1d69> |
| Working System Map | <https://www.arcgis.com/home/item.html?id=a3dd6fddb57846168ed9e1a9f13782b0> |
| Storm Event Webmap | <https://www.arcgis.com/home/item.html?id=bdfd390479054ca0943275bc4e0662ec> |
| Flood Damages June 2018 | <https://www.arcgis.com/home/item.html?id=f9a644ef576943549ac75382d0ba56e2> |
| HCDD1 Damage Assessment | <https://www.arcgis.com/home/item.html?id=9286802c6d1540de854e65a28989a002> |
| Hidalgo County FEMA Damage Assessment | <https://www.arcgis.com/home/item.html?id=53b2d29760e94fc88229d7524dbba6e5> |
| 2012 Bond Dashboard | <https://www.arcgis.com/home/item.html?id=4bbb6b3959124f62bf7b30389a6dddce> |
| 2018 Bond Dashboard | <https://hcdd1.maps.arcgis.com/apps/dashboards/d3c9a895241a49e1a28a762674131994> |
| 2023 Bond Dashboard | <https://hcdd1.maps.arcgis.com/apps/dashboards/f7722aadbef74bf29d76d144d49390e8> |
| 2023 Bond Program (StoryMap) | <https://www.arcgis.com/home/item.html?id=8fe792773ef54022820df1e07b988789> |
| 2012 / 2018 / 2023 Bond web maps | <https://www.arcgis.com/home/item.html?id=dd80cec1e78044e183637fcd0d960f22>, <https://www.arcgis.com/home/item.html?id=def43e7d9fe54eb8a9c3a60967411d10>, <https://www.arcgis.com/home/item.html?id=7ba2f73521464879ba10acc62290c472> |
| HCDD1 District Projects | <https://www.arcgis.com/home/item.html?id=40da5a923154485cac2256bf3daec571> |
| HCDD1 Master Dashboard | <https://www.arcgis.com/home/item.html?id=8abf134d9c83476fbe57f923e03028c6> |

The district's data terms of use were not found; the layers credit "Hidalgo
County Drainage District No. 1". Confirm reuse with the district before
publishing this project outside the course.
