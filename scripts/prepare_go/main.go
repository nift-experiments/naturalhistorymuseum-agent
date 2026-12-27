package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const niftVersion = "v4.20.0"

var families = []string{"specimens", "indexlots", "artefacts"}

type famCfg struct {
	packageName string
	resourceID  string
	label       string
	short       string
	licenceName string
	licenceURL  string
	licenceCode string
}

var famCfgMap = map[string]famCfg{
	"specimens": {"collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb", "Specimen", "specimen", "CC0 1.0 Universal", "https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"},
	"indexlots": {"collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3", "Index Lot", "index lot", "Creative Commons Attribution", "http://www.opendefinition.org/licenses/cc-by", "cc-by"},
	"artefacts": {"collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d", "Artefact", "artefact", "Creative Commons Attribution", "http://www.opendefinition.org/licenses/cc-by", "cc-by"},
}

var departments = []struct{ name, slug, code string }{
	{"Entomology", "entomology", "BMNH(E)"},
	{"Zoology", "zoology", "ZOO"},
	{"Botany", "botany", "BOT"},
	{"Palaeontology", "palaeontology", "PAL"},
	{"Mineralogy", "mineralogy", "MIN"},
}

type groupDef struct {
	Label  string
	Fields [][2]string
}

var specimenGroups = []groupDef{
	{"Classification", [][2]string{{"scientificName", "Scientific name"}, {"scientificNameAuthorship", "Author"}, {"kingdom", "Kingdom"}, {"phylum", "Phylum"}, {"class", "Class"}, {"order", "Order"}, {"family", "Family"}, {"genus", "Genus"}, {"subgenus", "Subgenus"}, {"specificEpithet", "Species"}, {"infraspecificEpithet", "Subspecies"}, {"higherClassification", "Higher classification"}, {"taxonRank", "Taxon rank"}}},
	{"Location", [][2]string{{"labelLocality", "Label locality"}, {"locality", "Locality"}, {"stateProvince", "State province"}, {"mine", "Mine"}, {"miningDistrict", "Mining district"}, {"viceCounty", "Vice County"}, {"country", "Country"}, {"continent", "Continent"}, {"island", "Island"}, {"islandGroup", "Island group"}, {"waterBody", "Water body"}, {"higherGeography", "Higher geography"}, {"decimalLatitude", "Decimal latitude"}, {"decimalLongitude", "Decimal longitude"}, {"verbatimLatitude", "Verbatim latitude"}, {"verbatimLongitude", "Verbatim longitude"}, {"coordinateUncertaintyInMeters", "Coordinate uncertainty"}, {"centroid", "Centroid"}, {"maxError", "Max error"}, {"geodeticDatum", "Geodetic datum"}, {"georeferenceProtocol", "Georeference protocol"}, {"minimumElevationInMeters", "Minimum elevation(m)"}, {"maximumElevationInMeters", "Maximum elevation(m)"}, {"minimumDepthInMeters", "Minimum depth(m)"}, {"maximumDepthInMeters", "Maximum depth(m)"}}},
	{"Collection event", [][2]string{{"recordedBy", "Recorded by"}, {"recordNumber", "Record number"}, {"year", "Year"}, {"month", "Month"}, {"day", "Day"}, {"eventTime", "Event time"}, {"expedition", "Expedition"}, {"habitat", "Habitat"}, {"vessel", "Vessel"}, {"samplingProtocol", "Sampling protocol"}}},
	{"Identification", [][2]string{{"identifiedBy", "Identified by"}, {"dateIdentified", "Date identified"}, {"identificationQualifier", "Identification qualifier"}, {"typeStatus", "Type status"}}},
	{"Specimen", [][2]string{{"catalogNumber", "Catalogue number"}, {"collectionCode", "Collection code"}, {"subDepartment", "Sub department"}, {"otherCatalogNumbers", "Other catalog numbers"}, {"registrationCode", "Registration code"}, {"kindOfObject", "Kind of object"}, {"preparations", "Preparations"}, {"preparationType", "Preparation type"}, {"preservative", "Preservative"}, {"collectionKind", "Collection kind"}, {"collectionName", "Collection name"}, {"donorName", "Donor name"}, {"kindOfCollection", "Kind of collection"}, {"observedWeight", "Observed weight"}, {"individualCount", "Individual count"}, {"sex", "Sex"}, {"lifeStage", "Life stage"}, {"catalogueDescription", "Catalogue description"}}},
	{"Mineralogy", [][2]string{{"dateRegistered", "Date registered"}, {"occurrence", "Occurrence"}, {"commodity", "Commodity"}, {"depositType", "Deposit type"}, {"texture", "Texture"}, {"identificationAsRegistered", "Identification as registered"}, {"identificationDescription", "Identification description"}, {"identificationVariety", "Identification variety"}, {"identificationOther", "Identification other"}, {"hostRock", "Host rock"}, {"age", "Age"}, {"ageType", "Age type"}, {"geologyRegion", "Geology region"}, {"mineralComplex", "Mineral complex"}, {"tectonicProvince", "Tectonic province"}, {"registeredWeight", "Registered weight"}}},
	{"Stratigraphy", [][2]string{{"earliestEonOrLowestEonothem", "Earliest eon/lowest eonothem"}, {"latestEonOrHighestEonothem", "Latest eon/highest eonothem"}, {"earliestEraOrLowestErathem", "Earliest era/lowest erathem"}, {"latestEraOrHighestErathem", "Latest era/highest erathem"}, {"earliestPeriodOrLowestSystem", "Earliest period/lowest system"}, {"latestPeriodOrHighestSystem", "Latest period/highest system"}, {"earliestEpochOrLowestSeries", "Earliest epoch/lowest series"}, {"latestEpochOrHighestSeries", "Latest epoch/highest series"}, {"earliestAgeOrLowestStage", "Earliest age/lowest stage"}, {"latestAgeOrHighestStage", "Latest age/highest stage"}, {"lowestBiostratigraphicZone", "Lowest biostratigraphic zone"}, {"highestBiostratigraphicZone", "Highest biostratigraphic zone"}, {"group", "Group"}, {"formation", "Formation"}, {"member", "Member"}, {"bed", "Bed"}, {"chronostratigraphy", "Chronostratigraphy"}, {"lithostratigraphy", "Lithostratigraphy"}}},
	{"Meteorites", [][2]string{{"meteoriteType", "Meteorite type"}, {"meteoriteGroup", "Meteorite group"}, {"chondriteAchondrite", "Chondrite Achondrite"}, {"meteoriteClass", "Meteorite class"}, {"petrologyType", "Petrology type"}, {"petrologySubtype", "Petrology subtype"}, {"recovery", "Recovery"}, {"recoveryDate", "Recovery date"}, {"recoveryWeight", "Recovery weight"}}},
	{"Botany", [][2]string{{"exsiccata", "Exsiccata"}, {"exsiccataNumber", "Exsiccata number"}, {"plantDescription", "Plant description"}, {"cultivated", "Cultivated"}}},
	{"Zoology", [][2]string{{"populationCode", "Population code"}, {"nestShape", "Nest shape"}, {"nestSite", "Nest site"}, {"clutchSize", "Clutch size"}, {"setMark", "Set mark"}, {"barcode", "Barcode"}, {"extractionMethod", "Extraction method"}, {"resuspendedIn", "Resuspended in"}, {"totalVolume", "Total volume"}, {"partType", "Part type"}}},
	{"Record", [][2]string{{"_id", "Record ID"}, {"occurrenceID", "Occurrence ID"}, {"modified", "Modified"}, {"created", "Created"}, {"recordType", "Record type"}, {"institutionCode", "Institution code"}, {"basisOfRecord", "Basis of record"}, {"occurrenceStatus", "Occurrence status"}, {"gbifID", "GBIF ID"}, {"gbifIssue", "GBIF issue"}, {"associatedMediaCount", "Associated media count"}}},
}

var indexlotGroups = []groupDef{
	{"Classification", [][2]string{{"currentScientificName", "Scientific name"}, {"scientificName", "Scientific name (verbatim)"}, {"scientificNameAuthorship", "Author"}, {"kingdom", "Kingdom"}, {"phylum", "Phylum"}, {"class", "Class"}, {"order", "Order"}, {"family", "Family"}, {"genus", "Genus"}, {"subgenus", "Subgenus"}, {"specificEpithet", "Species"}, {"infraspecificEpithet", "Subspecies"}, {"higherClassification", "Higher classification"}, {"taxonRank", "Taxon rank"}}},
	{"Specimen", [][2]string{{"type", "Type"}, {"media", "Media"}, {"british", "British"}}},
	{"Material details", [][2]string{{"material", "Material"}, {"kindOfMaterial", "Kind of material"}, {"kindOfMedia", "Kind of media"}, {"materialCount", "Count"}, {"materialSex", "Sex"}, {"materialStage", "Stage"}, {"materialTypes", "Types"}, {"materialPrimaryTypeNumber", "Primary type number"}}},
	{"Record", [][2]string{{"_id", "Record ID"}, {"modified", "Modified"}, {"created", "Created"}, {"associatedMediaCount", "Associated media count"}}},
}

func humanize(k string) string {
	var b strings.Builder
	for i, r := range k {
		if i == 0 {
			b.WriteString(strings.ToUpper(string(r)))
		} else if r >= 'A' && r <= 'Z' {
			b.WriteByte(' ')
			b.WriteRune(r)
		} else if r == '_' {
			b.WriteByte(' ')
		} else {
			b.WriteRune(r)
		}
	}
	s := b.String()
	s = strings.ReplaceAll(s, "Id", "ID")
	return s
}

func asString(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		return x
	case json.Number:
		return x.String()
	case bool:
		if x {
			return "true"
		}
		return "false"
	case float64:
		return strconv.FormatFloat(x, 'f', -1, 64)
	case []any:
		parts := make([]string, 0, len(x))
		for _, it := range x {
			s := asString(it)
			if s != "" {
				parts = append(parts, s)
			}
		}
		return strings.Join(parts, ", ")
	case map[string]any:
		b, _ := json.Marshal(x)
		return string(b)
	default:
		return fmt.Sprint(x)
	}
}

func cleanText(s string) string {
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.ReplaceAll(s, "\x00", "")
	return strings.TrimSpace(s)
}

func isEmptyVal(v any) bool {
	if v == nil {
		return true
	}
	switch x := v.(type) {
	case string:
		return strings.TrimSpace(x) == ""
	case []any:
		return len(x) == 0
	case map[string]any:
		return len(x) == 0
	}
	return false
}

func valString(v any) string {
	return cleanText(asString(v))
}

func deptFor(fam string, m map[string]any) string {
	if fam == "indexlots" {
		return "Index Lots"
	}
	if fam == "artefacts" {
		return "Artefacts"
	}
	cc := strings.ToLower(strings.TrimSpace(asString(m["collectionCode"])))
	switch cc {
	case "bmnh(e)":
		return "Entomology"
	case "zoo":
		return "Zoology"
	case "bot":
		return "Botany"
	case "pal":
		return "Palaeontology"
	case "min":
		return "Mineralogy"
	}
	if cc == "" {
		return "Unassigned"
	}
	return asString(m["collectionCode"])
}

func deptSlug(name string) string {
	for _, d := range departments {
		if d.name == name {
			return d.slug
		}
	}
	return strings.ToLower(strings.ReplaceAll(name, " ", "-"))
}

func routeName(fam, rid, mode string) string {
	if mode == "agent" {
		return fam + "/" + rid
	}
	c := famCfgMap[fam]
	return "dataset/" + c.packageName + "/resource/" + c.resourceID + "/record/" + rid
}

func recordTemplate(fam, mode string) string {
	if mode == "agent" {
		return "templates/record.html"
	}
	switch fam {
	case "specimens":
		return "templates/record_specimen.html"
	case "indexlots":
		return "templates/record_indexlot.html"
	case "artefacts":
		return "templates/record_artefact.html"
	}
	return "templates/record.html"
}

func mediaText(m map[string]any) string {
	keys := []struct{ k, label string }{
		{"title", "Title"}, {"creator", "Creator"}, {"category", "Category"}, {"type", "Type"}, {"format", "Format"},
		{"license", "Licence"}, {"rightsHolder", "Rights holder"}, {"PixelXDimension", "Width"}, {"PixelYDimension", "Height"},
		{"created", "Created"}, {"modified", "Modified"}, {"assetID", "Asset ID"}, {"_id", "Media ID"},
	}
	parts := []string{}
	for _, kv := range keys {
		if v := valString(m[kv.k]); v != "" {
			parts = append(parts, kv.label+": "+v)
		}
	}
	return strings.Join(parts, " | ")
}

type mediaRow struct {
	Text string   `json:"t"`
	Link string   `json:"l"`
	Meta []string `json:"m,omitempty"`
}

func buildMedia(m map[string]any) ([]mediaRow, int) {
	raw, _ := m["associatedMedia"].([]any)
	rows := make([]mediaRow, 0, len(raw))
	for _, it := range raw {
		mm, ok := it.(map[string]any)
		if !ok {
			continue
		}
		rows = append(rows, mediaRow{Text: mediaText(mm), Link: valString(mm["identifier"])})
	}
	count := len(rows)
	if c := asString(m["associatedMediaCount"]); c != "" {
		if n, err := strconv.Atoi(c); err == nil && n > count {
			count = n
		}
	}
	return rows, count
}

func buildFieldGroups(m map[string]any, fam string) [][]string {
	defs := specimenGroups
	if fam == "indexlots" {
		defs = indexlotGroups
	}
	used := map[string]bool{"_id": true, "associatedMedia": true}
	sections := [][]string{}
	if fam != "artefacts" {
		for _, g := range defs {
			flat := []string{}
			for _, f := range g.Fields {
				used[f[0]] = true
				v := m[f[0]]
				if isEmptyVal(v) {
					continue
				}
				s := valString(v)
				if s == "" {
					continue
				}
				flat = append(flat, f[1]+": "+s)
			}
			if len(flat) > 0 {
				sections = append(sections, []string{g.Label, strings.Join(flat, "\n")})
			}
		}
	}
	rest := []string{}
	for k, v := range m {
		if used[k] || isEmptyVal(v) {
			continue
		}
		if valString(v) == "" {
			continue
		}
		rest = append(rest, k)
	}
	sort.Strings(rest)
	if len(rest) > 0 {
		label := "Other fields"
		if fam == "artefacts" {
			label = "Record details"
		}
		flat := make([]string, 0, len(rest))
		for _, k := range rest {
			flat = append(flat, humanize(k)+": "+valString(m[k]))
		}
		sections = append(sections, []string{label, strings.Join(flat, "\n")})
	}
	return sections
}

func titleAndSci(m map[string]any, fam string) (title, sci, cat, occ string) {
	cat = valString(m["catalogNumber"])
	occ = valString(m["occurrenceID"])
	sci = valString(m["scientificName"])
	if fam == "indexlots" {
		if c := valString(m["currentScientificName"]); c != "" {
			sci = c
		}
		title = sci
	} else if fam == "artefacts" {
		title = valString(m["artefactName"])
		sci = ""
	} else {
		title = cat
		if title == "" {
			title = occ
		}
	}
	if title == "" {
		title = valString(m["_id"])
	}
	return
}

func makeMeta(fam string, m map[string]any, title, sci, cat, occ, loc, country, dept string) string {
	parts := []string{}
	if sci != "" {
		parts = append(parts, sci)
	}
	if cat != "" {
		parts = append(parts, "Catalogue "+cat)
	}
	if occ != "" && occ != title {
		parts = append(parts, "Occurrence "+occ)
	}
	if loc != "" || country != "" {
		l := strings.Trim(strings.TrimSpace(loc+", "+country), ", ")
		parts = append(parts, l)
	}
	base := famCfgMap[fam].label + " record"
	if dept != "" {
		base += " · " + dept
	}
	base += " · Natural History Museum, London"
	if len(parts) > 0 {
		return base + ": " + strings.Join(parts, " · ")
	}
	return base
}

type builtRecord struct {
	ctx    map[string]any
	search map[string]any
	rid    string
	name   string
	title  string
	fam    string
	tpl    string
	url    string
	dept   string
}

func buildRecord(m map[string]any, fam, mode string) (*builtRecord, error) {
	rid := valString(m["_id"])
	if rid == "" {
		return nil, fmt.Errorf("missing _id")
	}
	if strings.ContainsAny(rid, "/\\") {
		return nil, fmt.Errorf("invalid _id %q", rid)
	}
	name := routeName(fam, rid, mode)
	title, sci, cat, occ := titleAndSci(m, fam)
	dept := deptFor(fam, m)
	loc := valString(m["locality"])
	if loc == "" {
		loc = valString(m["labelLocality"])
	}
	if loc == "" && fam == "artefacts" {
		loc = valString(m["artefactDescription"])
	}
	country := valString(m["country"])
	state := valString(m["stateProvince"])
	coll := valString(m["collectionCode"])
	ts := valString(m["typeStatus"])
	taxFam := valString(m["family"])
	gen := valString(m["genus"])
	mat := valString(m["kindOfMaterial"])
	higher := valString(m["higherClassification"])
	subDept := valString(m["subDepartment"])
	recBy := valString(m["recordedBy"])
	kindObj := valString(m["kindOfObject"])
	url := "/" + name
	srcURL := "https://data.nhm.ac.uk/dataset/" + famCfgMap[fam].packageName + "/resource/" + famCfgMap[fam].resourceID + "/record/" + rid
	media, mediaCount := buildMedia(m)
	lic := map[string]any{
		"name": famCfgMap[fam].licenceName, "uri": famCfgMap[fam].licenceURL, "code": famCfgMap[fam].licenceCode,
	}
	ctx := map[string]any{
		"f": fam, "fl": famCfgMap[fam].label, "id": name, "rid": rid, "url": url, "t": title,
		"m":   makeMeta(fam, m, title, sci, cat, occ, loc, country, dept),
		"sci": sci, "cat": cat, "occ": occ, "loc": loc, "country": country, "coll": coll,
		"dept": dept, "ts": ts, "tf": taxFam, "gen": gen, "mat": mat,
		"licence": lic, "src": srcURL, "mod": valString(m["modified"]), "created": valString(m["created"]),
		"media": media, "mc": mediaCount,
	}
	sections := buildFieldGroups(m, fam)
	summary := ""
	if fam == "artefacts" {
		summary = valString(m["artefactDescription"])
	}
	ctx["summary"] = summary
	if sci != "" {
		ctx["heading"] = sci
	} else if fam == "artefacts" && summary != "" {
		ctx["heading"] = title
	} else {
		ctx["heading"] = title
	}
	if mode == "faithful" {
		// Round-two optimisation: retain every labelled field as preformatted
		// section text so Nift renders one loop over sections instead of tens of
		// thousands of per-field template iterations at seven-million-page scale.
		ctx["sections"] = sections
	} else {
		// compact preformatted facts
		var sb strings.Builder
		for _, sec := range sections {
			if sb.Len() > 0 {
				sb.WriteString("\n\n")
			}
			sb.WriteString(sec[0])
			sb.WriteString("\n")
			sb.WriteString(sec[1])
		}
		ctx["x"] = sb.String()
	}
	searchText := strings.Join([]string{title, sci, cat, occ, loc, state, country, coll, dept, ts, taxFam, gen, mat, higher, subDept, recBy, kindObj}, " ")
	search := map[string]any{
		"id": name, "family": fam, "url": url, "title": title, "sci": sci, "cat": cat, "occ": occ,
		"loc": loc, "country": country, "coll": coll, "dept": dept, "type_status": ts,
		"tax_family": taxFam, "genus": gen, "material": mat, "text": searchText,
	}
	return &builtRecord{ctx: ctx, search: search, rid: rid, name: name, title: title, fam: fam, tpl: recordTemplate(fam, mode), url: url, dept: dept}, nil
}

func searchFromContext(ctx map[string]any) map[string]any {
	get := func(k string) string {
		if ctx == nil {
			return ""
		}
		if v, ok := ctx[k].(string); ok {
			return v
		}
		return ""
	}
	m := map[string]any{
		"id": ctx["id"], "family": ctx["f"], "url": ctx["url"], "title": ctx["t"],
		"sci": get("sci"), "cat": get("cat"), "occ": get("occ"), "loc": get("loc"),
		"country": get("country"), "coll": get("coll"), "dept": get("dept"),
		"type_status": get("ts"), "tax_family": get("tf"), "genus": get("gen"),
		"material": get("mat"),
	}
	m["text"] = strings.Join([]string{get("t"), get("sci"), get("cat"), get("occ"), get("loc"), get("country"), get("coll"), get("dept"), get("ts"), get("tf"), get("gen"), get("mat")}, " ")
	return m
}

func writeJSONFile(path string, v any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return err
	}
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, b, 0644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

func contextPath(root, name string) string {
	return filepath.Join(root, "generated", "data", "routes", name+".json")
}

func baseContextPrefixes(root string, mode string) error {
	gen := filepath.Join(root, "generated")
	for _, d := range []string{filepath.Join(gen, "data", "routes"), filepath.Join(gen, "search"), filepath.Join(root, ".nift")} {
		if err := os.MkdirAll(d, 0755); err != nil {
			return err
		}
	}
	for _, fam := range families {
		var dir string
		if mode == "agent" {
			dir = filepath.Join(gen, "data", "routes", fam)
		} else {
			c := famCfgMap[fam]
			dir = filepath.Join(gen, "data", "routes", "dataset", c.packageName, "resource", c.resourceID, "record")
		}
		if err := os.MkdirAll(dir, 0755); err != nil {
			return err
		}
	}
	return nil
}

type rawChunk struct {
	seq     int
	fam     string
	records []map[string]any
}

type chunkResult struct {
	seq      int
	fam      string
	records  int
	ctxBytes int64
	lines    []byte
	routes   []byte
	search   []byte
	dept     map[string]int
	err      error
}

func processChunk(ch rawChunk, root, mode string) chunkResult {
	res := chunkResult{seq: ch.seq, fam: ch.fam, dept: map[string]int{}}
	var tb, rb, sb bytes.Buffer
	for _, m := range ch.records {
		br, err := buildRecord(m, ch.fam, mode)
		if err != nil {
			res.err = err
			return res
		}
		b, err := json.Marshal(br.ctx)
		if err != nil {
			res.err = err
			return res
		}
		p := contextPath(root, br.name)
		if err := os.WriteFile(p, b, 0644); err != nil {
			res.err = err
			return res
		}
		res.ctxBytes += int64(len(b))
		clearName := map[string]any{"name": br.name, "title": "", "template": br.tpl}
		line, _ := json.Marshal(clearName)
		tb.Write(line)
		tb.WriteByte('\n')
		rline, _ := json.Marshal(map[string]any{"id": br.name, "url": br.url, "family": br.fam, "title": br.title})
		rb.Write(rline)
		rb.WriteByte('\n')
		sline, _ := json.Marshal(br.search)
		sb.Write(sline)
		sb.WriteByte('\n')
		res.dept[br.dept]++
		res.records++
	}
	res.lines = tb.Bytes()
	res.routes = rb.Bytes()
	res.search = sb.Bytes()
	return res
}

func allocateLimits(limit int, totals map[string]int) map[string]int {
	out := map[string]int{}
	grand := 0
	for _, f := range families {
		grand += totals[f]
	}
	if limit <= 0 || grand == 0 {
		for _, f := range families {
			out[f] = totals[f]
		}
		return out
	}
	if limit >= grand {
		for _, f := range families {
			out[f] = totals[f]
		}
		return out
	}
	type part struct {
		fam  string
		frac float64
	}
	parts := []part{}
	used := 0
	for _, f := range families {
		exact := float64(limit) * float64(totals[f]) / float64(grand)
		n := int(exact)
		if n == 0 && limit >= len(families) && totals[f] > 0 {
			n = 1
		}
		if n > totals[f] {
			n = totals[f]
		}
		out[f] = n
		used += n
		frac := exact - float64(n)
		if n == 1 && exact < 1 {
			frac = -1
		}
		parts = append(parts, part{f, frac})
	}
	if used > limit {
		for _, f := range families {
			if out[f] > 1 {
				out[f]--
				used--
				if used == limit {
					break
				}
			}
		}
	}
	sort.Slice(parts, func(i, j int) bool {
		if parts[i].frac == parts[j].frac {
			return parts[i].fam < parts[j].fam
		}
		return parts[i].frac > parts[j].frac
	})
	for used < limit {
		progress := false
		for _, p := range parts {
			if used >= limit {
				break
			}
			if out[p.fam] < totals[p.fam] {
				out[p.fam]++
				used++
				progress = true
			}
		}
		if !progress {
			break
		}
	}
	return out
}

func rawFiles(famDir string) ([]string, error) {
	files := []string{}
	pages, _ := filepath.Glob(filepath.Join(famDir, "page-*.json.gz"))
	if len(pages) > 0 {
		sort.Strings(pages)
		return pages, nil
	}
	entries, err := os.ReadDir(famDir)
	if err != nil {
		return nil, err
	}
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		n := e.Name()
		low := strings.ToLower(n)
		if strings.Contains(n, "checkpoint") || strings.Contains(n, "manifest") {
			continue
		}
		if strings.HasSuffix(low, ".json") || strings.HasSuffix(low, ".jsonl") || strings.HasSuffix(low, ".json.gz") || strings.HasSuffix(low, ".jsonl.gz") || strings.HasSuffix(low, ".ndjson") || strings.HasSuffix(low, ".ndjson.gz") {
			files = append(files, filepath.Join(famDir, n))
		}
	}
	sort.Strings(files)
	return files, nil
}

func iterFilesRecords(files []string, limit int, yield func(map[string]any) (bool, error)) error {
	count := 0
	for _, path := range files {
		if limit > 0 && count >= limit {
			break
		}
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		var r io.Reader = f
		var gz *gzip.Reader
		if strings.HasSuffix(strings.ToLower(path), ".gz") {
			gz, err = gzip.NewReader(f)
			if err != nil {
				f.Close()
				return err
			}
			r = gz
		}
		br := bufio.NewReaderSize(r, 1<<20)
		low := strings.ToLower(path)
		if strings.Contains(low, ".jsonl") || strings.Contains(low, ".ndjson") {
			sc := bufio.NewScanner(br)
			sc.Buffer(make([]byte, 64*1024), 64*1024*1024)
			for sc.Scan() {
				line := bytes.TrimSpace(sc.Bytes())
				if len(line) == 0 {
					continue
				}
				dec := json.NewDecoder(bytes.NewReader(line))
				dec.UseNumber()
				var m map[string]any
				if err := dec.Decode(&m); err != nil {
					continue
				}
				count++
				cont, err := yield(m)
				if err != nil || !cont || (limit > 0 && count >= limit) {
					if gz != nil {
						gz.Close()
					}
					f.Close()
					return err
				}
			}
			if err := sc.Err(); err != nil {
				if gz != nil {
					gz.Close()
				}
				f.Close()
				return err
			}
		} else {
			// Detect array vs stream of objects
			peek, _ := br.Peek(4096)
			trim := bytes.TrimLeft(peek, " \t\r\n")
			if len(trim) > 0 && trim[0] == '{' {
				dec := json.NewDecoder(br)
				dec.UseNumber()
				for {
					var m map[string]any
					if err := dec.Decode(&m); err == io.EOF {
						break
					} else if err != nil {
						if gz != nil {
							gz.Close()
						}
						f.Close()
						return fmt.Errorf("%s: %w", path, err)
					}
					count++
					cont, err := yield(m)
					if err != nil || !cont || (limit > 0 && count >= limit) {
						if gz != nil {
							gz.Close()
						}
						f.Close()
						return err
					}
				}
			} else {
				dec := json.NewDecoder(br)
				dec.UseNumber()
				tok, err := dec.Token()
				if err != nil {
					if gz != nil {
						gz.Close()
					}
					f.Close()
					return err
				}
				if d, ok := tok.(json.Delim); !ok || d != '[' {
					if gz != nil {
						gz.Close()
					}
					f.Close()
					return fmt.Errorf("%s: expected JSON array", path)
				}
				for dec.More() {
					var m map[string]any
					if err := dec.Decode(&m); err != nil {
						if gz != nil {
							gz.Close()
						}
						f.Close()
						return fmt.Errorf("%s: %w", path, err)
					}
					count++
					cont, err := yield(m)
					if err != nil || !cont || (limit > 0 && count >= limit) {
						if gz != nil {
							gz.Close()
						}
						f.Close()
						return err
					}
				}
			}
		}
		if gz != nil {
			gz.Close()
		}
		f.Close()
	}
	return nil
}

type manifestInfo struct {
	CompletedAt  string `json:"completed_at"`
	TotalRecords int    `json:"total_records"`
	Families     map[string]struct {
		RecordsAcquired int              `json:"records_acquired"`
		TotalApiAtStart int              `json:"total_api_at_start"`
		Pages           []map[string]any `json:"pages"`
	} `json:"families"`
	Datasets map[string]map[string]any `json:"datasets"`
}

func readManifest(rawRoot string) manifestInfo {
	var m manifestInfo
	b, err := os.ReadFile(filepath.Join(rawRoot, "manifest.json"))
	if err == nil {
		_ = json.Unmarshal(b, &m)
	}
	return m
}

func datasetContext(mf manifestInfo, fam string, count int, mode string) map[string]any {
	c := famCfgMap[fam]
	notes := ""
	title := "Collection " + fam
	doi := ""
	licTitle := c.licenceName
	licURL := c.licenceURL
	if ds, ok := mf.Datasets[fam]; ok {
		if s, ok := ds["title"].(string); ok && s != "" {
			title = s
		}
		if s, ok := ds["notes"].(string); ok {
			notes = s
		}
		if s, ok := ds["doi"].(string); ok {
			doi = s
		}
		if s, ok := ds["license_title"].(string); ok && s != "" {
			licTitle = s
		}
		if s, ok := ds["license_url"].(string); ok && s != "" {
			licURL = s
		}
	}
	official := "https://data.nhm.ac.uk/dataset/" + c.packageName
	return map[string]any{
		"f": "pages", "id": "dataset/" + c.packageName, "url": "/dataset/" + c.packageName,
		"t": title, "m": notes, "package": c.packageName, "resource_id": c.resourceID, "family": fam,
		"label": c.label, "count": count, "notes": notes, "doi": doi,
		"licence":  map[string]any{"name": licTitle, "uri": licURL, "code": c.licenceCode},
		"official": official, "src": official,
	}
}

type metaReport struct {
	Engine       string         `json:"engine"`
	Mode         string         `json:"mode"`
	Seconds      float64        `json:"seconds"`
	Routes       int            `json:"routes"`
	Records      int            `json:"records"`
	Families     map[string]int `json:"families"`
	Departments  map[string]int `json:"departments"`
	ContextBytes int64          `json:"context_bytes"`
	SearchBytes  int64          `json:"search_bytes"`
	Workers      int            `json:"workers"`
	Raw          string         `json:"raw"`
	Limit        int            `json:"limit"`
	Generated    string         `json:"generated"`
}

func writeSiteAndBase(root, rawRoot, mode string, meta *metaReport, mf manifestInfo) ([]map[string]any, error) {
	gen := filepath.Join(root, "generated")
	famCounts := []map[string]any{}
	for _, fam := range families {
		url := "/search?family=" + fam
		if mode == "agent" {
			url = "/search?family=" + fam
		}
		famCounts = append(famCounts, map[string]any{"key": fam, "label": famCfgMap[fam].label + "s", "count": meta.Families[fam], "url": url, "template": recordTemplate(fam, mode)})
	}
	depts := []map[string]any{}
	for _, d := range departments {
		depts = append(depts, map[string]any{"name": d.name, "slug": d.slug, "code": d.code, "count": meta.Departments[d.name], "url": "/search/" + d.slug})
	}
	datasets := []map[string]any{}
	for _, fam := range families {
		dc := datasetContext(mf, fam, meta.Families[fam], mode)
		datasets = append(datasets, dc)
	}
	site := map[string]any{
		"generated": meta.Generated, "mode": mode, "version": "Nift " + niftVersion,
		"total": meta.Records, "families": famCounts, "departments": depts, "datasets": datasets,
		"snapshot": mf.CompletedAt, "raw_snapshot_total": mf.TotalRecords,
	}
	if err := writeJSONFile(filepath.Join(gen, "data", "routes", "_site.json"), site); err != nil {
		return nil, err
	}
	base := []map[string]any{}
	add := func(name, title, tpl, url, ctype string, ctx map[string]any) error {
		ctx["f"] = "pages"
		ctx["id"] = name
		ctx["url"] = url
		ctx["t"] = title
		ctx["mode"] = mode
		if _, ok := ctx["m"]; !ok {
			ctx["m"] = ""
		}
		if err := writeJSONFile(contextPath(root, name), ctx); err != nil {
			return err
		}
		base = append(base, map[string]any{"name": name, "title": title, "template": tpl, "url": url, "family": "pages"})
		return nil
	}
	if err := add("index", "Natural History Museum London Data Portal — Nift migration experiment", "templates/index.html", "/", "home", map[string]any{"heading": "Natural History Museum London Data Portal", "sub": "Experimental static migration of public collection metadata"}); err != nil {
		return nil, err
	}
	if err := add("search", "Search the collections — NHM Data Portal migration experiment", "templates/search.html", "/search", "search", map[string]any{"heading": "Search the collections"}); err != nil {
		return nil, err
	}
	if err := add("about", "About this migration — NHM Data Portal migration experiment", "templates/about.html", "/about", "about", map[string]any{"heading": "About this migration"}); err != nil {
		return nil, err
	}
	if err := add("licences", "Data, rights and attribution — NHM Data Portal migration experiment", "templates/licences.html", "/licences", "licences", map[string]any{"heading": "Data, rights and attribution"}); err != nil {
		return nil, err
	}
	if err := add("developers", "Developers and data — NHM Data Portal migration experiment", "templates/developers.html", "/developers", "developers", map[string]any{"heading": "Developers and data"}); err != nil {
		return nil, err
	}
	for _, fam := range families {
		c := famCfgMap[fam]
		name := "dataset/" + c.packageName
		dc := datasetContext(mf, fam, meta.Families[fam], mode)
		if err := add(name, dc["t"].(string)+" — NHM Data Portal migration experiment", "templates/dataset.html", "/"+name, "dataset", dc); err != nil {
			return nil, err
		}
	}
	for _, d := range departments {
		name := "search/" + d.slug
		ctx := map[string]any{"heading": d.name + " collection", "department": d.name, "slug": d.slug, "code": d.code, "count": meta.Departments[d.name], "family": "", "label": ""}
		if err := add(name, d.name+" collection — NHM Data Portal migration experiment", "templates/department.html", "/"+name, "department", ctx); err != nil {
			return nil, err
		}
	}
	// family browse pages
	for _, fam := range families {
		name := "collections/" + fam
		ctx := map[string]any{"heading": famCfgMap[fam].label + " records", "family": fam, "label": famCfgMap[fam].label, "count": meta.Families[fam], "department": "", "code": "", "slug": ""}
		if err := add(name, famCfgMap[fam].label+" records — NHM Data Portal migration experiment", "templates/department.html", "/"+name, "collection", ctx); err != nil {
			return nil, err
		}
	}
	return base, nil
}

func runFull(rawRoot, root, mode string, workers, limit int) error {
	t0 := time.Now()
	mf := readManifest(rawRoot)
	if err := baseContextPrefixes(root, mode); err != nil {
		return err
	}
	totals := map[string]int{}
	for _, fam := range families {
		if v, ok := mf.Families[fam]; ok && v.RecordsAcquired > 0 {
			totals[fam] = v.RecordsAcquired
		} else {
			switch fam {
			case "specimens":
				totals[fam] = 6343174
			case "indexlots":
				totals[fam] = 861584
			case "artefacts":
				totals[fam] = 33
			}
		}
	}
	if workers <= 0 {
		workers = runtime.NumCPU()
	}
	if workers > 32 {
		workers = 32
	}
	if workers < 1 {
		workers = 1
	}
	gen := filepath.Join(root, "generated")
	// open output files
	trackedPath := filepath.Join(root, ".nift", "tracked.json")
	trackedTmp := trackedPath + ".tmp"
	tf, err := os.Create(trackedTmp)
	if err != nil {
		return err
	}
	tw := bufio.NewWriterSize(tf, 1<<20)
	tw.WriteString("{\"tracked\":[\n")
	routesPath := filepath.Join(gen, "routes.jsonl")
	_ = os.Remove(filepath.Join(gen, "routes-overlay.jsonl"))
	rf, err := os.Create(routesPath)
	if err != nil {
		return err
	}
	rw := bufio.NewWriterSize(rf, 1<<20)
	searchFiles := map[string]*bufio.Writer{}
	searchHandles := map[string]*os.File{}
	for _, fam := range families {
		f, err := os.Create(filepath.Join(gen, "search", fam+".jsonl"))
		if err != nil {
			return err
		}
		searchHandles[fam] = f
		searchFiles[fam] = bufio.NewWriterSize(f, 1<<20)
	}
	jobs := make(chan rawChunk, workers*2)
	results := make(chan chunkResult, workers*2)
	var wg sync.WaitGroup
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for ch := range jobs {
				results <- processChunk(ch, root, mode)
			}
		}()
	}
	limits := allocateLimits(limit, totals)
	// producer streaming raw records into chunks
	var prodErr error
	go func() {
		seq := 0
		for _, fam := range families {
			lim := limits[fam]
			if lim <= 0 {
				continue
			}
			if lim > totals[fam] {
				lim = totals[fam]
			}
			files, err := rawFiles(filepath.Join(rawRoot, fam))
			if err != nil || len(files) == 0 {
				if prodErr == nil {
					prodErr = fmt.Errorf("no raw files for %s: %v", fam, err)
				}
				break
			}
			buf := make([]map[string]any, 0, 1000)
			flush := func() {
				if len(buf) == 0 {
					return
				}
				recs := buf
				buf = make([]map[string]any, 0, 1000)
				jobs <- rawChunk{seq: seq, fam: fam, records: recs}
				seq++
			}
			n := 0
			err = iterFilesRecords(files, lim, func(m map[string]any) (bool, error) {
				buf = append(buf, m)
				n++
				if len(buf) >= 1000 {
					flush()
				}
				return n < lim, nil
			})
			if err != nil {
				prodErr = err
				break
			}
			flush()
			if lim > 0 && n < lim {
				// tolerate fewer records only if totals were inaccurate? report error
				prodErr = fmt.Errorf("family %s: requested %d records, found %d", fam, lim, n)
				break
			}
		}
		close(jobs)
		wg.Wait()
		close(results)
	}()
	meta := &metaReport{Engine: "go", Mode: mode, Families: map[string]int{}, Departments: map[string]int{}, Workers: workers, Raw: rawRoot, Limit: limit}
	pending := map[int]chunkResult{}
	nextSeq := 0
	first := true
	trackedCount := 0
	for r := range results {
		if r.err != nil {
			return fmt.Errorf("prepare %s: %w", r.fam, r.err)
		}
		pending[r.seq] = r
		for {
			cur, ok := pending[nextSeq]
			if !ok {
				break
			}
			delete(pending, nextSeq)
			for _, line := range bytes.Split(bytes.TrimSpace(cur.lines), []byte("\n")) {
				if len(line) == 0 {
					continue
				}
				if !first {
					tw.WriteString(",\n")
				}
				first = false
				tw.Write(line)
				trackedCount++
			}
			rw.Write(cur.routes)
			if w := searchFiles[cur.fam]; w != nil {
				w.Write(cur.search)
			}
			meta.Records += cur.records
			meta.Families[cur.fam] += cur.records
			for k, v := range cur.dept {
				meta.Departments[k] += v
			}
			meta.ContextBytes += cur.ctxBytes
			meta.SearchBytes += int64(len(cur.search))
			nextSeq++
			if trackedCount > 0 && trackedCount%250000 < 1000 {
				fmt.Fprintf(os.Stderr, "prepared %d records...\n", trackedCount)
			}
		}
	}
	if prodErr != nil {
		return prodErr
	}
	meta.Generated = time.Now().UTC().Format(time.RFC3339)
	base, err := writeSiteAndBase(root, rawRoot, mode, meta, mf)
	if err != nil {
		return err
	}
	for _, p := range base {
		if !first {
			tw.WriteString(",\n")
		}
		first = false
		line, _ := json.Marshal(map[string]any{"name": p["name"], "title": p["title"], "template": p["template"]})
		tw.Write(line)
		trackedCount++
		rline, _ := json.Marshal(map[string]any{"id": p["name"], "url": p["url"], "family": "pages", "title": p["title"]})
		rw.Write(rline)
		rw.WriteByte('\n')
	}
	meta.Routes = trackedCount
	meta.Seconds = round3(time.Since(t0).Seconds())
	tw.WriteString("\n]}\n")
	if err := tw.Flush(); err != nil {
		return err
	}
	if err := tf.Close(); err != nil {
		return err
	}
	if err := os.Rename(trackedTmp, trackedPath); err != nil {
		return err
	}
	if err := rw.Flush(); err != nil {
		return err
	}
	if err := rf.Close(); err != nil {
		return err
	}
	for fam, w := range searchFiles {
		if err := w.Flush(); err != nil {
			return err
		}
		if err := searchHandles[fam].Close(); err != nil {
			return err
		}
	}
	if err := writeJSONFile(filepath.Join(gen, "prepare-meta.json"), meta); err != nil {
		return err
	}
	if err := writeJSONFile(filepath.Join(gen, "prepare-report.json"), map[string]any{
		"engine": meta.Engine, "mode": meta.Mode, "seconds": meta.Seconds, "routes": meta.Routes,
		"families": meta.Families, "departments": meta.Departments, "context_bytes": meta.ContextBytes,
		"search_bytes": meta.SearchBytes, "workers": meta.Workers, "raw": meta.Raw, "limit": meta.Limit,
	}); err != nil {
		return err
	}
	return nil
}

func round3(f float64) float64 {
	return float64(int(f*1000+0.5)) / 1000
}

func round6(f float64) float64 {
	return float64(int(f*1000000+0.5)) / 1000000
}

type changeEvent struct {
	Op     string         `json:"op"`
	Family string         `json:"family"`
	ID     string         `json:"id"`
	Record map[string]any `json:"record"`
}

type changeLine struct {
	Op  string         `json:"op"`
	Old map[string]any `json:"old,omitempty"`
	New map[string]any `json:"new,omitempty"`
}

func rewriteTracked(path string, addLine []byte, deleteName string) error {
	in, err := os.Open(path)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	out, err := os.Create(tmp)
	if err != nil {
		in.Close()
		return err
	}
	w := bufio.NewWriterSize(out, 1<<20)
	w.WriteString("{\"tracked\":[\n")
	first := true
	sc := bufio.NewScanner(in)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	prefix := []byte("{\"name\":\"" + deleteName + "\"")
	for sc.Scan() {
		line := bytes.TrimSpace(sc.Bytes())
		if len(line) < 10 || !bytes.HasPrefix(line, []byte("{\"name\":\"")) {
			continue
		}
		if deleteName != "" && bytes.HasPrefix(line, prefix) {
			continue
		}
		line = bytes.TrimSuffix(line, []byte(","))
		if !first {
			w.WriteString(",\n")
		}
		first = false
		w.Write(line)
	}
	if err := sc.Err(); err != nil {
		in.Close()
		out.Close()
		os.Remove(tmp)
		return err
	}
	in.Close()
	if len(addLine) > 0 {
		if !first {
			w.WriteString(",\n")
		}
		w.Write(addLine)
	}
	w.WriteString("\n]}\n")
	if err := w.Flush(); err != nil {
		out.Close()
		os.Remove(tmp)
		return err
	}
	if err := out.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, path)
}

func appendTrackedLine(path string, line []byte) error {
	f, err := os.OpenFile(path, os.O_RDWR, 0644)
	if err != nil {
		return err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return err
	}
	size := st.Size()
	if size < 4 {
		return fmt.Errorf("tracked registry too short")
	}
	tail := make([]byte, 64)
	n := int64(64)
	if n > size {
		n = size
	}
	if _, err := f.ReadAt(tail[:n], size-n); err != nil {
		return err
	}
	t := bytes.TrimSpace(tail[:n])
	if !bytes.HasSuffix(t, []byte("]}")) {
		return fmt.Errorf("unexpected tracked registry suffix")
	}
	// remove the final newline+closing braces (last 4 bytes "\n]}\n")
	cut := size - 4
	probe := make([]byte, 128)
	m := int64(128)
	if m > cut {
		m = cut
	}
	if _, err := f.ReadAt(probe[:m], cut-m); err != nil {
		return err
	}
	trimmed := bytes.TrimSpace(probe[:m])
	sep := []byte(",\n")
	if bytes.HasSuffix(trimmed, []byte("[")) {
		sep = []byte("\n")
	}
	if err := f.Truncate(cut); err != nil {
		return err
	}
	if _, err := f.Seek(cut, io.SeekStart); err != nil {
		return err
	}
	if _, err := f.Write(sep); err != nil {
		return err
	}
	if _, err := f.Write(line); err != nil {
		return err
	}
	if _, err := f.Write([]byte("\n]}\n")); err != nil {
		return err
	}
	return nil
}

func readJSONMapFile(path string) (map[string]any, bool) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, false
	}
	var m map[string]any
	if err := json.Unmarshal(b, &m); err != nil {
		return nil, false
	}
	return m, true
}

func updateJSONMapFile(path string, updates map[string]any) error {
	m, _ := readJSONMapFile(path)
	if m == nil {
		m = map[string]any{}
	}
	for k, v := range updates {
		m[k] = v
	}
	return writeJSONFile(path, m)
}

func refreshIncrementalBase(root, mode string, meta *metaReport) ([]string, error) {
	gen := filepath.Join(root, "generated")
	sitePath := filepath.Join(gen, "data", "routes", "_site.json")
	site, _ := readJSONMapFile(sitePath)
	if site == nil {
		site = map[string]any{}
	}
	famCounts := make([]map[string]any, 0, len(families))
	for _, fam := range families {
		c := famCfgMap[fam]
		famCounts = append(famCounts, map[string]any{"key": fam, "label": c.label + "s", "count": meta.Families[fam], "url": "/search?family=" + fam, "template": recordTemplate(fam, mode)})
		pageName := "collections/" + fam
		ctx, ok := readJSONMapFile(contextPath(root, pageName))
		if !ok {
			ctx = map[string]any{"f": "pages", "id": pageName, "url": "/" + pageName, "t": c.label + " records — NHM Data Portal migration experiment", "mode": mode, "heading": c.label + " records", "family": fam, "label": c.label, "department": "", "code": "", "slug": "", "m": ""}
		}
		ctx["count"] = meta.Families[fam]
		if err := writeJSONFile(contextPath(root, pageName), ctx); err != nil {
			return nil, err
		}
	}
	depts := make([]map[string]any, 0, len(departments))
	for _, d := range departments {
		depts = append(depts, map[string]any{"name": d.name, "slug": d.slug, "code": d.code, "count": meta.Departments[d.name], "url": "/search/" + d.slug})
		pageName := "search/" + d.slug
		ctx, ok := readJSONMapFile(contextPath(root, pageName))
		if !ok {
			ctx = map[string]any{"f": "pages", "id": pageName, "url": "/" + pageName, "t": d.name + " collection — NHM Data Portal migration experiment", "mode": mode, "heading": d.name + " collection", "department": d.name, "slug": d.slug, "code": d.code, "family": "", "label": "", "m": ""}
		}
		ctx["count"] = meta.Departments[d.name]
		if err := writeJSONFile(contextPath(root, pageName), ctx); err != nil {
			return nil, err
		}
	}
	datasets := make([]map[string]any, 0, len(families))
	for _, fam := range families {
		c := famCfgMap[fam]
		pageName := "dataset/" + c.packageName
		ctx, ok := readJSONMapFile(contextPath(root, pageName))
		if !ok {
			ctx = map[string]any{"f": "pages", "id": pageName, "url": "/" + pageName, "t": "Collection " + fam, "mode": mode, "package": c.packageName, "resource_id": c.resourceID, "family": fam, "label": c.label, "count": meta.Families[fam], "m": ""}
		}
		ctx["count"] = meta.Families[fam]
		if err := writeJSONFile(contextPath(root, pageName), ctx); err != nil {
			return nil, err
		}
		datasets = append(datasets, ctx)
	}
	site["generated"] = meta.Generated
	site["mode"] = mode
	site["version"] = "Nift " + niftVersion
	site["total"] = meta.Records
	site["families"] = famCounts
	site["departments"] = depts
	site["datasets"] = datasets
	if err := writeJSONFile(sitePath, site); err != nil {
		return nil, err
	}
	affected := []string{"index", "search", "about", "licences", "developers"}
	for _, fam := range families {
		c := famCfgMap[fam]
		affected = append(affected, "dataset/"+c.packageName, "collections/"+fam)
	}
	for _, d := range departments {
		affected = append(affected, "search/"+d.slug)
	}
	return affected, nil
}

func runIncremental(root, mode string, changed []string) error {
	t0 := time.Now()
	phaseTimings := os.Getenv("NIFT_R3_PHASE_TIMINGS") == "1"
	phase := map[string]float64{}
	addPhase := func(name string, d time.Duration) {
		if phaseTimings {
			phase[name] = round6(phase[name] + d.Seconds())
		}
	}
	tParse := time.Now()
	events := []changeEvent{}
	for _, p := range changed {
		b, err := os.ReadFile(p)
		if err != nil {
			return err
		}
		var one changeEvent
		if err := json.Unmarshal(b, &one); err == nil && one.Op != "" {
			events = append(events, one)
			continue
		}
		var arr []changeEvent
		if err := json.Unmarshal(b, &arr); err != nil {
			return fmt.Errorf("parse change event %s: %w", p, err)
		}
		events = append(events, arr...)
	}
	addPhase("parse_events", time.Since(tParse))
	batchPath := filepath.Join(root, "generated", "tracked-batch.jsonl")
	batchLines := []string{}
	routeOverlayPath := filepath.Join(root, "generated", "routes-overlay.jsonl")
	routeOverlayLines := []string{}
	_ = os.Remove(batchPath)
	changesPath := filepath.Join(root, "generated", "changes.jsonl")
	cf, err := os.Create(changesPath + ".tmp")
	if err != nil {
		return err
	}
	cw := bufio.NewWriterSize(cf, 1<<20)
	applied := 0
	metaPath := filepath.Join(root, "generated", "prepare-meta.json")
	var meta metaReport
	if b, err := os.ReadFile(metaPath); err == nil {
		_ = json.Unmarshal(b, &meta)
	}
	if meta.Families == nil {
		meta.Families = map[string]int{}
	}
	if meta.Departments == nil {
		meta.Departments = map[string]int{}
	}
	affectedNames := []string{}
	deletedNames := []string{}
	addedNames := []string{}
	addedSet := map[string]bool{}
	searchChanges := 0
	skippedUnchangedSearch := 0
	hasAdd := false
	tEvents := time.Now()
	for _, ev := range events {
		tEvent := time.Now()
		fam := ev.Family
		if fam == "" && ev.Record != nil {
			if s := valString(ev.Record["_family"]); s != "" {
				fam = s
			}
		}
		if fam == "" {
			return fmt.Errorf("event missing family")
		}
		if _, ok := famCfgMap[fam]; !ok {
			return fmt.Errorf("unknown family %s", fam)
		}
		rid := ev.ID
		if rid == "" && ev.Record != nil {
			rid = valString(ev.Record["_id"])
		}
		if rid == "" {
			return fmt.Errorf("event missing id")
		}
		if i := strings.LastIndex(rid, "/"); i >= 0 {
			rid = rid[i+1:]
		}
		name := routeName(fam, rid, mode)
		cp := contextPath(root, name)
		var oldSearch map[string]any
		hadOld := false
		if b, err := os.ReadFile(cp); err == nil {
			var oldCtx map[string]any
			if json.Unmarshal(b, &oldCtx) == nil {
				oldSearch = searchFromContext(oldCtx)
				hadOld = true
			}
		}
		addPhase("read_old_context", time.Since(tEvent))
		switch ev.Op {
		case "delete":
			deletedNames = append(deletedNames, name)
			os.Remove(cp)
			os.Remove(filepath.Join(root, "public", name+".html"))
			// nift track creates a content placeholder; untrack does not delete associated artifacts.
			os.Remove(filepath.Join(root, "content", name+".html"))
			tTracked := time.Now()
			bl, _ := json.Marshal(map[string]any{"op": "remove", "name": name})
			batchLines = append(batchLines, string(bl))
			addPhase("tracked_update", time.Since(tTracked))
			ch := changeLine{Op: "delete", Old: oldSearch}
			line, _ := json.Marshal(ch)
			cw.Write(line)
			cw.WriteByte('\n')
			if hadOld && meta.Families[fam] > 0 {
				meta.Families[fam]--
				meta.Records--
				meta.Routes--
			}
			if oldSearch != nil {
				if d, _ := oldSearch["dept"].(string); d != "" && meta.Departments[d] > 0 {
					meta.Departments[d]--
				}
			}
			ol, _ := json.Marshal(map[string]any{"op": "delete", "id": name})
			routeOverlayLines = append(routeOverlayLines, string(ol))
		case "update", "add":
			if ev.Op == "add" {
				hasAdd = true
			}
			if ev.Record == nil {
				return fmt.Errorf("event missing record")
			}
			if valString(ev.Record["_id"]) == "" {
				ev.Record["_id"] = rid
			}
			tBuild := time.Now()
			br, err := buildRecord(ev.Record, fam, mode)
			if err != nil {
				return err
			}
			addPhase("build_record", time.Since(tBuild))
			tWrite := time.Now()
			if err := writeJSONFile(cp, br.ctx); err != nil {
				return err
			}
			addPhase("write_context", time.Since(tWrite))
			if ev.Op == "add" {
				tAdd := time.Now()
				if !hadOld && !addedSet[br.name] {
					addedSet[br.name] = true
					bl, _ := json.Marshal(map[string]any{"op": "ensure", "name": br.name, "title": "", "template": br.tpl})
					batchLines = append(batchLines, string(bl))
					meta.Families[fam]++
					meta.Records++
					meta.Routes++
					if meta.Departments[br.dept] >= 0 {
						meta.Departments[br.dept]++
					}
					rl, _ := json.Marshal(map[string]any{"op": "add", "id": br.name, "url": br.url, "family": br.fam, "title": br.title})
					routeOverlayLines = append(routeOverlayLines, string(rl))
					addedNames = append(addedNames, br.name)
				}
				addPhase("tracked_routes_update", time.Since(tAdd))
			}
			affectedNames = append(affectedNames, br.name)
			if ev.Op == "update" && hadOld && oldSearch != nil && reflect.DeepEqual(oldSearch, br.search) {
				skippedUnchangedSearch++
			} else {
				ch := changeLine{Op: ev.Op, Old: oldSearch, New: br.search}
				cline, _ := json.Marshal(ch)
				cw.Write(cline)
				cw.WriteByte('\n')
				searchChanges++
			}
		default:
			return fmt.Errorf("unknown op %q", ev.Op)
		}
		applied++
	}
	addPhase("process_events_total", time.Since(tEvents))
	if len(routeOverlayLines) > 0 {
		tRoutes := time.Now()
		f, err := os.OpenFile(routeOverlayPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
		if err != nil {
			return err
		}
		if _, err := f.WriteString(strings.Join(routeOverlayLines, "\n") + "\n"); err != nil {
			f.Close()
			return err
		}
		if err := f.Close(); err != nil {
			return err
		}
		addPhase("routes_update", time.Since(tRoutes))
	}
	tFinal := time.Now()
	if err := cw.Flush(); err != nil {
		return err
	}
	if err := cf.Close(); err != nil {
		return err
	}
	if err := os.Rename(changesPath+".tmp", changesPath); err != nil {
		return err
	}
	if len(batchLines) > 0 {
		if err := os.WriteFile(batchPath+".tmp", []byte(strings.Join(batchLines, "\n")+"\n"), 0644); err != nil {
			return err
		}
		if err := os.Rename(batchPath+".tmp", batchPath); err != nil {
			return err
		}
	}
	meta.Generated = time.Now().UTC().Format(time.RFC3339)
	if hasAdd || len(deletedNames) > 0 {
		baseAffected, err := refreshIncrementalBase(root, mode, &meta)
		if err != nil {
			return err
		}
		affectedNames = append(affectedNames, baseAffected...)
	}
	_ = writeJSONFile(metaPath, meta)
	rep := map[string]any{"events": len(events), "applied": applied, "seconds": round3(time.Since(t0).Seconds()), "mode": mode, "affected_names": affectedNames, "added_names": addedNames, "deleted_names": deletedNames, "search_changes": searchChanges, "search_changes_skipped_unchanged": skippedUnchangedSearch, "needs_full_fallback": false}
	if phaseTimings {
		addPhase("finalize_meta_report", time.Since(tFinal))
		rep["phase_seconds"] = phase
	}
	return writeJSONFile(filepath.Join(root, "generated", "incremental-prepare-report.json"), rep)
}

func trackedContains(path, name string) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	prefix := []byte("{\"name\":\"" + name + "\"")
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	for sc.Scan() {
		if bytes.HasPrefix(bytes.TrimSpace(sc.Bytes()), prefix) {
			return true
		}
	}
	return false
}

func rewriteRoutesSet(path string, deleted map[string]bool) error {
	in, err := os.Open(path)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	out, err := os.Create(tmp)
	if err != nil {
		in.Close()
		return err
	}
	w := bufio.NewWriterSize(out, 1<<20)
	sc := bufio.NewScanner(in)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	needle := []byte("\"id\":\"")
	for sc.Scan() {
		line := sc.Bytes()
		if len(line) == 0 {
			continue
		}
		drop := false
		if i := bytes.Index(line, needle); i >= 0 {
			start := i + len(needle)
			if j := bytes.IndexByte(line[start:], '"'); j >= 0 {
				if deleted[string(line[start:start+j])] {
					drop = true
				}
			}
		}
		if drop {
			continue
		}
		w.Write(line)
		w.WriteByte('\n')
	}
	if err := sc.Err(); err != nil {
		in.Close()
		out.Close()
		os.Remove(tmp)
		return err
	}
	in.Close()
	if err := w.Flush(); err != nil {
		out.Close()
		os.Remove(tmp)
		return err
	}
	if err := out.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, path)
}

func rewriteRoutes(path, deleteID string) error {
	in, err := os.Open(path)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	out, err := os.Create(tmp)
	if err != nil {
		in.Close()
		return err
	}
	w := bufio.NewWriterSize(out, 1<<20)
	sc := bufio.NewScanner(in)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	prefix := []byte("{\"family\":\"")
	_ = prefix
	idNeedle := []byte("\"id\":" + strconv.Quote(deleteID))
	for sc.Scan() {
		line := sc.Bytes()
		if len(line) == 0 {
			continue
		}
		if bytes.Contains(line, idNeedle) {
			continue
		}
		w.Write(line)
		w.WriteByte('\n')
	}
	if err := sc.Err(); err != nil {
		in.Close()
		out.Close()
		os.Remove(tmp)
		return err
	}
	in.Close()
	if err := w.Flush(); err != nil {
		out.Close()
		os.Remove(tmp)
		return err
	}
	if err := out.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, path)
}

func main() {
	var opt struct {
		root, raw, mode string
		workers, limit  int
		changed         stringFlag
		previewOut      string
	}
	flag.StringVar(&opt.root, "root", ".", "project root")
	flag.StringVar(&opt.raw, "raw", "", "raw data root")
	flag.StringVar(&opt.mode, "mode", "faithful", "faithful or agent")
	flag.IntVar(&opt.workers, "workers", 0, "worker count")
	flag.IntVar(&opt.limit, "limit", 0, "deterministic total record limit (0 = all)")
	flag.Var(&opt.changed, "changed", "change-event JSON file")
	flag.StringVar(&opt.previewOut, "preview-out", "", "unused")
	flag.Parse()
	if opt.raw == "" {
		opt.raw = filepath.Join(opt.root, "..", "data", "nhm", "raw")
	}
	var err error
	if len(opt.changed) > 0 {
		err = runIncremental(opt.root, opt.mode, []string(opt.changed))
	} else {
		err = runFull(opt.raw, opt.root, opt.mode, opt.workers, opt.limit)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}

type stringFlag []string

func (s *stringFlag) String() string     { return strings.Join(*s, ",") }
func (s *stringFlag) Set(v string) error { *s = append(*s, v); return nil }
