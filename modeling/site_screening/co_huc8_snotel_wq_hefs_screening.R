# -----------------------------------------------------------------------------
# Screen Colorado HUC8 catchments for co-located SNOTEL SWE, organic carbon
# (TOC/DOC) surface water samples, and NWPS HEFS ensemble flow forecasts.
#
# A HUC8 "qualifies" when it has:
#   * >= `min_snotel_sites` SNOTEL stations, each with >= `min_years` water
#     years of (mostly) complete daily SWE, and
#   * >= 1 surface water site with >= `min_years` calendar years of TOC samples
#     OR >= `min_years` calendar years of DOC samples.
# HEFS QINE ensemble forecast locations are then looked up in the qualifying
# HUC8s and matched to the long-record TOC/DOC sites.
#
# Data sources
#   HUC8 polygons : nhdplusTools::get_huc() (USGS WBD)
#   SNOTEL        : snotelr (NRCS). HUC12 is parsed from the site description.
#   TOC/DOC       : dataRetrieval. Water Quality Portal for site discovery and
#                   non-USGS results; USGS Samples API (read_waterdata_samples)
#                   for USGS results, since WQP lacks USGS data after
#                   2024-03-11. Characteristic "Organic carbon"; TOC vs DOC is
#                   the sample fraction (Total/Unfiltered vs Dissolved/Filtered).
#   HEFS          : https://api.water.noaa.gov/hefs/v1/ (locations, headers)
#                   https://api.water.noaa.gov/nwps/v1/gauges (coords, USGS id)
#
# Outputs (written to data/site_screening/, which is git-ignored):
#   *_summary.csv tables and interactive maps (map_*.html) for each source
#   plus a combined map.
# -----------------------------------------------------------------------------

library(tidyverse)
library(sf)
library(snotelr)
library(dataRetrieval)
library(nhdplusTools)
library(mapview)
library(here)

# ---- Parameters --------------------------------------------------------------
min_years         <- 10   # years of record required for SNOTEL and TOC/DOC
min_snotel_sites  <- 2    # SNOTEL stations per HUC8 meeting min_years
min_swe_days_wy   <- 300  # non-missing SWE days for a water year to count
min_co_overlap    <- 0    # min share of a HUC8's area in Colorado (0 = every
                          # HUC8 that touches CO, including cross-border ones)
wq_site_types     <- c("Stream", "Lake, Reservoir, Impoundment")
hefs_match_km     <- 10   # max distance to pair a HEFS gauge with a WQ site

# Set to a vector of HUC8 codes to run on a subset (much faster), or NULL for
# all Colorado HUC8s. Test set: Cache la Poudre, Roaring Fork, Upper Yampa
test_huc8 <- NULL # c("10190007", "14010004", "14050001")

# Set to FALSE to skip the TOC/DOC step (section 3). HUC8s then qualify on
# SNOTEL alone, and HEFS is looked up in every SNOTEL-qualifying HUC8.
run_wq <- FALSE

out_dir    <- here("data", "site_screening",
                   paste0(if (is.null(test_huc8)) "all_co" else "test",
                          if (run_wq) "" else "_snotel_hefs"))
snotel_dir <- here("data", "site_screening", "snotel_cache") # shared cache
walk(c(out_dir, snotel_dir), dir.create, recursive = TRUE, showWarnings = FALSE)

mapviewOptions(fgb = FALSE) # keeps saved html maps self-contained

# Save a mapview object as an html file
save_map <- function(m, file) {
  htmlwidgets::saveWidget(
    m@map,
    file = file.path(out_dir, file),
    selfcontained = rmarkdown::pandoc_available()
  )
  message("Saved ", file.path(out_dir, file))
}

# ---- 1. Colorado HUC8 catchments ---------------------------------------------
co_boundary <- tigris::states(cb = TRUE, progress_bar = FALSE) %>%
  filter(STUSPS == "CO") %>%
  st_transform(4326)

huc8_raw <- (if (is.null(test_huc8)) {
  get_huc(AOI = co_boundary, type = "huc08")
} else {
  get_huc(id = test_huc8, type = "huc08")
}) %>%
  st_transform(4326) %>%
  st_make_valid()

# Every HUC8 that intersects Colorado is evaluated over its whole area
# (stations and samples in neighboring states count). co_frac is kept for
# reference; raise min_co_overlap to drop border slivers.
co_huc8 <- huc8_raw %>%
  mutate(area_total = st_area(geometry)) %>%
  st_intersection(st_geometry(co_boundary)) %>%
  mutate(co_frac = as.numeric(st_area(geometry) / area_total)) %>%
  st_drop_geometry() %>%
  filter(co_frac >= min_co_overlap) %>%
  select(huc8, co_frac) %>%
  inner_join(huc8_raw %>% select(huc8, huc8_name = name), by = "huc8") %>%
  st_as_sf()

message(nrow(co_huc8), " HUC8s overlap Colorado")

# ---- 2. SNOTEL SWE record -----------------------------------------------------
# HUC12 is embedded in the description, e.g. "Headwaters Alamosa River (130100020302)".
# Sites in neighboring states are kept when they fall in a Colorado HUC8.
snotel_meta <- snotel_info() %>%
  as_tibble() %>%
  filter(network == "SNTL") %>%
  mutate(
    huc12 = str_match(description, "\\((\\d{12})\\)")[, 2],
    huc8  = str_sub(huc12, 1, 8),
    meta_years = as.numeric(end - start) / 365.25
  ) %>%
  filter(huc8 %in% co_huc8$huc8)

# Only download stations that could pass: metadata span >= min_years and in a
# HUC8 with enough such stations
snotel_to_check <- snotel_meta %>%
  filter(meta_years >= min_years) %>%
  group_by(huc8) %>%
  filter(n() >= min_snotel_sites) %>%
  ungroup()

# Download daily SWE (cached per site so reruns are fast)
get_snotel_swe <- function(id) {
  cache <- file.path(snotel_dir, paste0("snotel_", id, ".rds"))
  if (file.exists(cache)) return(read_rds(cache))
  dat <- tryCatch(
    snotel_download(site_id = id, internal = TRUE) %>%
      as_tibble() %>%
      transmute(site_id, date = as.Date(date), swe_mm = snow_water_equivalent),
    error = function(e) {
      warning("SNOTEL download failed for site ", id, ": ", conditionMessage(e))
      NULL
    }
  )
  if (!is.null(dat)) write_rds(dat, cache)
  dat
}

snotel_swe <- map(snotel_to_check$site_id, get_snotel_swe) %>% list_rbind()

# Count complete water years (Oct 1 - Sep 30) of SWE per station
snotel_years <- snotel_swe %>%
  filter(!is.na(swe_mm)) %>%
  mutate(wy = year(date) + if_else(month(date) >= 10, 1, 0)) %>%
  count(site_id, wy, name = "n_days") %>%
  filter(n_days >= min_swe_days_wy) %>%
  group_by(site_id) %>%
  summarize(
    swe_years = n(),
    first_wy  = min(wy),
    last_wy   = max(wy),
    .groups = "drop"
  )

snotel_sites <- snotel_meta %>%
  left_join(snotel_years, by = "site_id") %>%
  mutate(
    swe_years = coalesce(swe_years, 0L),
    # sites not downloaded fall back to the metadata span (floor)
    years_shown = if_else(site_id %in% snotel_to_check$site_id,
                          swe_years, as.integer(floor(meta_years))),
    meets_years = swe_years >= min_years
  ) %>%
  st_as_sf(coords = c("longitude", "latitude"), crs = 4326, remove = FALSE)

snotel_huc_summary <- snotel_sites %>%
  st_drop_geometry() %>%
  group_by(huc8) %>%
  summarize(
    n_snotel        = n(),
    n_snotel_10yr   = sum(meets_years),
    snotel_ids_10yr = paste(site_id[meets_years], collapse = ", "),
    .groups = "drop"
  )

snotel_pass_huc <- snotel_huc_summary %>%
  filter(n_snotel_10yr >= min_snotel_sites) %>%
  pull(huc8)

# ---- 3. TOC / DOC surface water samples ---------------------------------------
if (run_wq) {

# 3a. Fast screen with the WQP summary service (site x year counts). It does
#     not split TOC vs DOC, so it's only used to find candidate sites.
wq_summary <- map(
  co_huc8$huc8,
  \(h) tryCatch(
    readWQPsummary(huc = h,
                   CharacteristicName = "Organic carbon",
                   siteType = wq_site_types),
    error = function(e) NULL
  )
) %>%
  list_rbind() %>%
  as_tibble()

wq_sites_all <- wq_summary %>%
  filter(ActivityCount > 0) %>%
  group_by(site_id   = MonitoringLocationIdentifier,
           site_name = MonitoringLocationName,
           site_type = ResolvedMonitoringLocationTypeName,
           org       = OrganizationFormalName,
           huc8      = HUCEightDigitCode,
           lat       = MonitoringLocationLatitude,
           lon       = MonitoringLocationLongitude) %>%
  summarize(
    n_samples  = sum(ActivityCount),
    n_years    = n_distinct(YearSummarized),
    first_year = min(YearSummarized),
    last_year  = max(YearSummarized),
    .groups = "drop"
  ) %>%
  filter(huc8 %in% co_huc8$huc8)

# 3b. Pull results for candidate sites (in a HUC8 that already passes the
#     SNOTEL test) and split TOC vs DOC by sample fraction.
#     The WQP summary has no USGS data after 2024-03-11, so USGS sites are
#     pulled from the USGS Samples API (read_waterdata_samples), which holds
#     their full record, and they're kept as candidates if they are within
#     the number of possibly-missing years of the threshold.
#     Samples API queries by HUC time out, so it's queried by site id.
usgs_wqp_cutoff  <- as.Date("2024-03-11")
usgs_missing_yrs <- year(Sys.Date()) - year(usgs_wqp_cutoff) + 1

wq_candidates <- wq_sites_all %>%
  filter(huc8 %in% snotel_pass_huc) %>%
  mutate(is_usgs = str_starts(site_id, "USGS-")) %>%
  filter(n_years >= min_years - if_else(is_usgs, usgs_missing_yrs, 0))

# Pull in batches; a failed batch warns and is skipped
pull_batches <- function(ids, fetch, batch_size) {
  if (length(ids) == 0) return(tibble())
  split(ids, ceiling(seq_along(ids) / batch_size)) %>%
    map(\(b) tryCatch(as_tibble(fetch(b)),
                      error = function(e) { warning(conditionMessage(e)); NULL })) %>%
    list_rbind()
}

oc_cols <- tibble(site_id = character(), date = as.Date(character()),
                  media = character(), fraction = character(), source = character())

# Non-USGS sites from the Water Quality Portal
wqp_results <- wq_candidates %>%
  filter(!is_usgs) %>%
  pull(site_id) %>%
  pull_batches(\(b) readWQPdata(siteid = b, CharacteristicName = "Organic carbon"),
               batch_size = 25)

# USGS sites from the USGS Samples API
usgs_results <- wq_candidates %>%
  filter(is_usgs) %>%
  pull(site_id) %>%
  pull_batches(\(b) read_waterdata_samples(monitoringLocationIdentifier = b,
                                           characteristic = "Organic carbon",
                                           dataProfile = "narrow"),
               batch_size = 10)

oc_samples <- bind_rows(
  oc_cols,
  if (nrow(wqp_results) > 0) wqp_results %>%
    transmute(site_id = MonitoringLocationIdentifier,
              date = as.Date(ActivityStartDate),
              media = ActivityMediaName,
              fraction = ResultSampleFractionText,
              source = "WQP"),
  if (nrow(usgs_results) > 0) usgs_results %>%
    transmute(site_id = Location_Identifier,
              date = as.Date(Activity_StartDate),
              media = Activity_Media,
              fraction = Result_SampleFraction,
              source = "USGS Samples API")
) %>%
  filter(media == "Water") %>%
  # WQP uses Total/Dissolved; the USGS Samples API uses Unfiltered/Filtered.
  # Anything else (e.g. USGS 00689, organic carbon in suspended sediment) is
  # neither TOC nor DOC and is dropped.
  mutate(analyte = case_when(
    str_detect(fraction, "^(Total|Unfiltered)") ~ "toc",
    str_detect(fraction, "^(Dissolved|Filtered)") ~ "doc"
  )) %>%
  filter(!is.na(analyte)) %>%
  distinct(site_id, analyte, date, source) %>%
  mutate(year = year(date))

wq_fraction_years <- oc_samples %>%
  group_by(site_id, analyte) %>%
  summarize(n_samples = n_distinct(date), n_years = n_distinct(year),
            .groups = "drop") %>%
  pivot_wider(names_from = analyte,
              values_from = c(n_samples, n_years),
              values_fill = 0)

# make sure all expected columns exist even if a fraction never shows up
for (col in c("n_samples_toc", "n_samples_doc", "n_years_toc", "n_years_doc")) {
  if (!col %in% names(wq_fraction_years)) wq_fraction_years[[col]] <- 0L
}

# Record totals from the pulled results (these replace the WQP summary values,
# which are out of date for USGS sites)
wq_record <- oc_samples %>%
  group_by(site_id) %>%
  summarize(oc_n_samples = n_distinct(date), oc_n_years = n_distinct(year),
            oc_first = min(year), oc_last = max(year),
            data_source = first(source), .groups = "drop")

wq_sites <- wq_sites_all %>%
  left_join(wq_fraction_years, by = "site_id") %>%
  left_join(wq_record, by = "site_id") %>%
  mutate(
    n_samples   = coalesce(oc_n_samples, n_samples),
    n_years     = coalesce(oc_n_years, n_years),
    first_year  = coalesce(oc_first, first_year),
    last_year   = coalesce(oc_last, last_year),
    data_source = coalesce(data_source, "WQP summary only"),

    across(c(n_samples_toc, n_samples_doc, n_years_toc, n_years_doc),
           \(x) coalesce(x, 0L)),
    meets_years = n_years_toc >= min_years | n_years_doc >= min_years
  ) %>%
  select(-starts_with("oc_")) %>%
  st_as_sf(coords = c("lon", "lat"), crs = 4326, remove = FALSE)

wq_huc_summary <- wq_sites %>%
  st_drop_geometry() %>%
  group_by(huc8) %>%
  summarize(
    n_wq_sites    = n(),
    n_wq_10yr     = sum(meets_years),
    wq_ids_10yr   = paste(site_id[meets_years], collapse = ", "),
    .groups = "drop"
  )

} else {
  message("Skipping TOC/DOC step (run_wq = FALSE)")
  wq_sites <- NULL
  wq_huc_summary <- tibble(huc8 = character(), n_wq_sites = integer(),
                           n_wq_10yr = integer(), wq_ids_10yr = character())
}

# ---- 4. Qualifying HUC8s ------------------------------------------------------
huc_summary <- co_huc8 %>%
  left_join(snotel_huc_summary, by = "huc8") %>%
  left_join(wq_huc_summary, by = "huc8") %>%
  mutate(
    across(c(n_snotel, n_snotel_10yr, n_wq_sites, n_wq_10yr),
           \(x) coalesce(x, 0L)),
    qualifies = n_snotel_10yr >= min_snotel_sites & (!run_wq | n_wq_10yr >= 1)
  )

qualifying_huc8 <- huc_summary %>% filter(qualifies)
message(nrow(qualifying_huc8), " HUC8s meet the ",
        if (run_wq) "SNOTEL and TOC/DOC criteria" else "SNOTEL criteria")

# ---- 5. HEFS ensemble forecast locations --------------------------------------
hefs_get <- function(url) {
  resp <- httr::GET(url, httr::accept_json())
  if (httr::status_code(resp) != 200) return(NULL)
  jsonlite::fromJSON(httr::content(resp, as = "text", encoding = "UTF-8"),
                     simplifyVector = TRUE)
}

# All HEFS locations that issue QINE (instantaneous flow) ensembles
hefs_qine_ids <- hefs_get("https://api.water.noaa.gov/hefs/v1/locations/") %>%
  as_tibble() %>%
  mutate(params = map_chr(parameters, \(p) paste(p$parameter_id, collapse = ","))) %>%
  filter(str_detect(params, "QINE")) %>%
  pull(location_id)

# NWPS gauges (with coordinates) inside the Colorado HUC8 extent
bb <- st_bbox(co_huc8)
nwps_gauges <- hefs_get(sprintf(
  "https://api.water.noaa.gov/nwps/v1/gauges?bbox.xmin=%.4f&bbox.ymin=%.4f&bbox.xmax=%.4f&bbox.ymax=%.4f&srid=EPSG_4326",
  bb["xmin"], bb["ymin"], bb["xmax"], bb["ymax"]
))$gauges %>%
  as_tibble() %>%
  transmute(lid, gauge_name = name, rfc = rfc$abbreviation,
            latitude, longitude)

hefs_gauges <- nwps_gauges %>% filter(lid %in% hefs_qine_ids)

# Some HEFS locations (e.g. FTDC2) are not in the NWPS gauge list; pull their
# coordinates from the HEFS header. NWS ids end in a state code, so check
# Colorado and the bordering states (cross-border HUC8s):
# C2 CO, U1 UT, W4 WY, N1 NE, K1 KS, O2 OK, N5 NM, A3 AZ
missing_co_ids <- setdiff(str_subset(hefs_qine_ids, "(C2|U1|W4|N1|K1|O2|N5|A3)$"),
                          hefs_gauges$lid)
hefs_header_coords <- map(missing_co_ids, \(id) {
  hdr <- hefs_get(paste0("https://api.water.noaa.gov/hefs/v1/headers/?location_id=",
                         id, "&parameter_id=QINE"))
  if (is.null(hdr) || length(hdr) == 0) return(NULL)
  tibble(lid = id, gauge_name = hdr$station_name[1], rfc = NA_character_,
         latitude = hdr$lat[1], longitude = hdr$lon[1])
}) %>%
  list_rbind()

hefs_sites <- bind_rows(hefs_gauges, hefs_header_coords) %>%
  st_as_sf(coords = c("longitude", "latitude"), crs = 4326, remove = FALSE) %>%
  st_join(co_huc8 %>% select(huc8, huc8_name), left = FALSE)

# Details for HEFS gauges in qualifying HUC8s: USGS id and latest forecast
hefs_detail <- function(id) {
  gauge <- hefs_get(paste0("https://api.water.noaa.gov/nwps/v1/gauges/", id))
  hdr   <- hefs_get(paste0("https://api.water.noaa.gov/hefs/v1/headers/?location_id=",
                           id, "&parameter_id=QINE"))
  tibble(
    lid = id,
    usgs_id = if (!is.null(gauge$usgsId) && gauge$usgsId != "") gauge$usgsId else NA_character_,
    latest_forecast = if (length(hdr) > 0) max(hdr$forecast_datetime) else NA_character_
  )
}

hefs_qualifying <- hefs_sites %>%
  filter(huc8 %in% qualifying_huc8$huc8) %>%
  left_join(map(.$lid, hefs_detail) %>% list_rbind(), by = "lid")

hefs_sites <- hefs_sites %>%
  left_join(hefs_qualifying %>% st_drop_geometry() %>%
              select(lid, usgs_id, latest_forecast), by = "lid")

# Pair HEFS gauges with long-record TOC/DOC sites: exact USGS id match first,
# otherwise the nearest qualifying WQ site in the same HUC8 within hefs_match_km
if (run_wq) {
wq_10yr <- wq_sites %>% filter(meets_years)

hefs_q_5070 <- st_transform(hefs_qualifying, 5070)
wq_10yr_5070 <- st_transform(wq_10yr, 5070)

hefs_wq_matches <- hefs_qualifying %>%
  st_drop_geometry() %>%
  mutate(candidates = map(seq_len(n()), \(i) {
    wq_10yr %>%
      st_drop_geometry() %>%
      mutate(dist_km = as.numeric(st_distance(hefs_q_5070[i, ], wq_10yr_5070)) / 1000) %>%
      filter(huc8 == hefs_q_5070$huc8[i], dist_km <= hefs_match_km) %>%
      select(wq_site_id = site_id, wq_site_name = site_name, dist_km,
             n_years_toc, n_years_doc)
  })) %>%
  unnest(candidates, keep_empty = TRUE) %>%
  mutate(usgs_match = coalesce(wq_site_id == paste0("USGS-", usgs_id), FALSE)) %>%
  group_by(lid) %>%
  arrange(desc(usgs_match), dist_km, .by_group = TRUE) %>%
  slice(1) %>%
  ungroup() %>%
  select(huc8, huc8_name, lid, gauge_name, rfc, usgs_id, latest_forecast,
         wq_site_id, wq_site_name, usgs_match, dist_km,
         n_years_toc, n_years_doc)
}

# ---- 6. Write tables ----------------------------------------------------------
huc_summary %>%
  st_drop_geometry() %>%
  mutate(n_hefs = map_int(huc8, \(h) sum(hefs_sites$huc8 == h))) %>%
  arrange(desc(qualifies), desc(n_snotel_10yr)) %>%
  write_csv(file.path(out_dir, "huc8_summary.csv"))
snotel_sites %>% st_drop_geometry() %>% write_csv(file.path(out_dir, "snotel_site_summary.csv"))
hefs_sites %>% st_drop_geometry() %>% write_csv(file.path(out_dir, "hefs_site_summary.csv"))
hefs_qualifying %>% st_drop_geometry() %>% write_csv(file.path(out_dir, "hefs_qualifying_huc8.csv"))
if (run_wq) {
  wq_sites %>% st_drop_geometry() %>% write_csv(file.path(out_dir, "toc_doc_site_summary.csv"))
  hefs_wq_matches %>% write_csv(file.path(out_dir, "hefs_toc_doc_matches.csv"))
}

# ---- 7. Interactive maps ------------------------------------------------------
huc_layer <- huc_summary %>%
  mutate(status = if_else(qualifies, "Qualifies", "Does not qualify")) %>%
  select(huc8, huc8_name, status, n_snotel, n_snotel_10yr, n_wq_sites, n_wq_10yr)

map_huc <- mapview(huc_layer, zcol = "status",
                   col.regions = c("grey80", "#1b9e77"),
                   alpha.regions = 0.25, layer.name = "HUC8")

snotel_layer <- snotel_sites %>%
  select(site_id, site_name, huc8, years_of_swe = years_shown,
         first_wy, last_wy, meets_years, elev)

map_snotel <- map_huc +
  mapview(snotel_layer, zcol = "years_of_swe", layer.name = "SNOTEL years of SWE",
          col.regions = hcl.colors(10, "Blues 3", rev = TRUE), cex = 6)

if (run_wq) {
wq_layer <- wq_sites %>%
  select(site_id, site_name, site_type, org, huc8, n_samples, n_years,
         first_year, last_year, n_years_toc, n_years_doc, meets_years,
         data_source) %>%
  arrange(n_years) # draw long-record sites on top

map_wq <- map_huc +
  mapview(wq_layer, zcol = "n_years", layer.name = "TOC/DOC years sampled",
          col.regions = hcl.colors(10, "Oranges", rev = TRUE),
          cex = pmin(3 + log10(wq_layer$n_samples) * 3, 14))
}

hefs_layer <- hefs_sites %>%
  select(lid, gauge_name, rfc, huc8, usgs_id, latest_forecast)

map_hefs <- map_huc +
  mapview(hefs_layer, layer.name = "HEFS QINE forecast points",
          col.regions = "purple", cex = 7)

map_all <- map_huc +
  mapview(snotel_layer, layer.name = "SNOTEL", col.regions = "#2166ac", cex = 5) +
  mapview(hefs_layer, layer.name = "HEFS", col.regions = "purple", cex = 7)
if (run_wq) {
  map_all <- map_all +
    mapview(wq_layer %>% filter(meets_years),
            layer.name = paste0("TOC/DOC >= ", min_years, " yr"),
            col.regions = "#e66101", cex = 5)
}

save_map(map_snotel, "map_snotel.html")
if (run_wq) save_map(map_wq, "map_toc_doc.html")
save_map(map_hefs,   "map_hefs.html")
save_map(map_all,    "map_combined.html")

# Print in an interactive session
if (interactive()) {
  print(map_snotel); if (run_wq) print(map_wq); print(map_hefs); print(map_all)
}

qualifying_huc8 %>% st_drop_geometry() %>%
  select(huc8, huc8_name, n_snotel_10yr, n_wq_10yr) %>%
  print(n = Inf)
if (run_wq) print(hefs_wq_matches, n = Inf, width = Inf)
hefs_qualifying %>% st_drop_geometry() %>%
  select(huc8, huc8_name, lid, gauge_name, rfc, usgs_id, latest_forecast) %>%
  print(n = Inf, width = Inf)
