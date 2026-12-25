using System; using System.Collections.Generic; using System.Globalization; using System.IO; using System.IO.Compression;
using System.Linq; using System.Text.RegularExpressions; using System.Xml.Linq;
class Service { public int Interval; public double? Done, Left; public double Due { get { return Done.Value + Interval; } } }
class Work { public DateTime? D; public string When, Hours, Service, Text; }
class Engine { public List<Work> Works = new List<Work>(), Older = new List<Work>(); // Older: earlier work, last 12 months only
  public int No; public double? Hours; public DateTime? HxDate; public List<Service> Services = new List<Service>();
  public List<Service> Known { get { return Services.Where(s => s.Left != null).OrderBy(s => s.Left).ToList(); } } }
class Job { public string No, Text; }
class Book { public Dictionary<int, List<Job>> Jobs = new Dictionary<int, List<Job>>(); public bool JobsFromExcel; public DateTime? Date; public string File; public List<Engine> Engines = new List<Engine>(); }
static class Reader {
  static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
  static IEnumerable<XElement> Tags(XContainer n, string t) { return n.Descendants().Where(e => e.Name.LocalName == t); }
  static string Attr(XElement e, string n) { var a = e.Attributes().FirstOrDefault(x => x.Name.LocalName == n); return a == null ? "" : a.Value; }
  static string Text(XElement n) { return string.Concat(Tags(n, "t").Where(t => t.Parent.Name.LocalName != "rPh").Select(t => t.Value)); }
  static XDocument Part(ZipArchive z, string name) { var e = z.GetEntry(name); if (e == null) return null; using (var s = e.Open()) return XDocument.Load(s); }
  public static Book Read(string path) {
    var ms = new MemoryStream();
    // Shared access: works while the file is open in Excel, and never locks it for others.
    using (var f = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete)) f.CopyTo(ms);
    ms.Position = 0;
    using (var z = new ZipArchive(ms, ZipArchiveMode.Read)) {
      var wb = Part(z, "xl/workbook.xml"); if (wb == null) throw new Exception("not an .xlsx workbook");
      var ss = Part(z, "xl/sharedStrings.xml"); var str = ss == null ? new List<string>() : Tags(ss, "si").Select(Text).ToList();
      var rel = Tags(Part(z, "xl/_rels/workbook.xml.rels"), "Relationship").ToDictionary(r => Attr(r, "Id"), r => Attr(r, "Target"));
      bool d1904 = Tags(wb, "workbookPr").Any(p => Attr(p, "date1904") == "1" || Attr(p, "date1904") == "true");
      foreach (var sh in Tags(wb, "sheet").OrderBy(s => Regex.IsMatch(Attr(s, "name"), @"engine\s*hours", RegexOptions.IgnoreCase) ? 0 : 1)) {
        string id = sh.Attributes().Where(a => a.Name.LocalName == "id" && a.Name.NamespaceName != "").Select(a => a.Value).FirstOrDefault(), t;
        if (id == null || !rel.TryGetValue(id, out t)) continue;
        var x = Part(z, t.StartsWith("/") ? t.Substring(1) : "xl/" + t); if (x == null) continue;
        var g = Grid(x, str);
        var b = Model(g, d1904); if (b != null) { b.File = Path.GetFileName(path); foreach (var o in Tags(wb, "sheet").Where(q => Is(Attr(q, "name"), @"service\s*schedule"))) { string oi = o.Attributes().Where(q => q.Name.LocalName == "id" && q.Name.NamespaceName != "").Select(q => q.Value).FirstOrDefault(), ot; if (oi != null && rel.TryGetValue(oi, out ot)) try { Schedule(Grid(Part(z, ot.StartsWith("/") ? ot.Substring(1) : "xl/" + ot), str), b); } catch { } } foreach (var o in Tags(wb, "sheet").Where(q => Is(Attr(q, "name"), @"other\s*work"))) { string oi = o.Attributes().Where(q => q.Name.LocalName == "id" && q.Name.NamespaceName != "").Select(q => q.Value).FirstOrDefault(), ot; if (oi != null && rel.TryGetValue(oi, out ot)) try { Other(Grid(Part(z, ot.StartsWith("/") ? ot.Substring(1) : "xl/" + ot), str), b, d1904); } catch { } } return b; }
      }
    }
    throw new Exception("no Engine Hours sheet in the usual layout");
  }
  static SortedDictionary<int, SortedDictionary<int, object>> Grid(XDocument x, List<string> str) {
        var g = new SortedDictionary<int, SortedDictionary<int, object>>();
        foreach (var c in Tags(x, "c")) {
          var m = Regex.Match(Attr(c, "r"), @"^([A-Z]+)(\d+)$"); if (!m.Success) continue;
          string ty = Attr(c, "t"); var v = Tags(c, "v").FirstOrDefault(); object val; double d;
          if (ty == "e" || ty == "b" || (v == null && ty != "inlineStr")) continue;
          if (ty == "inlineStr") val = Text(c); else if (ty == "s") val = str[int.Parse(v.Value, Inv)]; else if (ty == "str") val = v.Value;
          else if (double.TryParse(v.Value, NumberStyles.Float, Inv, out d)) val = d; else continue;
          var s = val as string;
          if (s != null) { s = s.Trim(); if (s == "") continue; val = s; if (Regex.IsMatch(s, @"^\d+([.,]\d+)?$")) val = double.Parse(s.Replace(',', '.'), Inv); }
          int row = int.Parse(m.Groups[2].Value, Inv), col = m.Groups[1].Value.Aggregate(0, (a, ch) => a * 26 + ch - 64);
          if (!g.ContainsKey(row)) g[row] = new SortedDictionary<int, object>(); g[row][col] = val;
        }
        return g;
  }
  static object At(SortedDictionary<int, SortedDictionary<int, object>> g, int r, int c) { SortedDictionary<int, object> q; object o; return g.TryGetValue(r, out q) && q.TryGetValue(c, out o) ? o : null; }
  static bool Is(object o, string p) { return o is string && Regex.IsMatch((string)o, p, RegexOptions.IgnoreCase); }
  // Finds everything by its label, not by a fixed cell address, so inserted rows do no harm.
  static Book Model(SortedDictionary<int, SortedDictionary<int, object>> g, bool d1904) {
    Func<double, DateTime> date = n => (d1904 ? new DateTime(1904, 1, 1) : new DateTime(1899, 12, 30)).AddDays(Math.Floor(n));
    int hdr = 0, hx = 0; var b = new Book();
    foreach (var r in g) foreach (var kv in r.Value) {
      if (hdr == 0 && Is(kv.Value, @"^engine hours$")) hdr = r.Key;
      else if (hx == 0 && Is(kv.Value, @"^heat exchanger changed")) hx = r.Key;
      else if (Is(kv.Value, @"^engine\s*\d+$")) {
        int no = int.Parse(Regex.Match((string)kv.Value, @"\d+").Value); if (b.Engines.Any(e => e.No == no) || !Is(At(g, r.Key + 1, kv.Key), "^service$")) continue;
        int cc = Enumerable.Range(kv.Key + 1, 4).FirstOrDefault(k => Is(At(g, r.Key + 1, k), "^completed$")); if (cc == 0) continue;
        var en = new Engine { No = no };
        for (int q = r.Key + 2; At(g, q, kv.Key) is double; q++) en.Services.Add(new Service { Interval = (int)(double)At(g, q, kv.Key), Done = At(g, q, cc) as double? });
        if (en.Services.Count > 0) b.Engines.Add(en);
      }
    }
    if (hdr == 0 || b.Engines.Count == 0) return null;
    foreach (var v in g[hdr].Values) if (v is double && (double)v > 30000) { b.Date = date((double)v); break; }
    foreach (var e in b.Engines) {
      int c = g[hdr].Where(k => k.Value is double && (double)k.Value == e.No).Select(k => k.Key).FirstOrDefault(); if (c == 0) continue;
      e.Hours = At(g, hdr + 1, c) as double?; var h = hx > 0 ? At(g, hx, c) as double? : null; if (h > 30000) e.HxDate = date(h.Value);
      foreach (var s in e.Services) s.Left = s.Done + s.Interval - e.Hours;
    }
    b.Engines = b.Engines.OrderBy(e => e.No).ToList(); try { WorkDone(g, b, d1904); } catch { } return b;
  }
  static DateTime Day(double n, bool d1904) { return (d1904 ? new DateTime(1904, 1, 1) : new DateTime(1899, 12, 30)).AddDays(Math.Floor(n)); }
  static DateTime? Date(object o, bool d1904) { return o is double && (double)o > 30000 ? Day((double)o, d1904) : (DateTime?)null; }
  static string Str(object o, bool d1904, bool asDate) { if (o == null) return ""; if (o is double) return asDate && (double)o > 30000 ? Day((double)o, d1904).ToString("d MMM yyyy", Inv) : ((double)o).ToString("0.##", Inv); return ((string)o).Trim(); }
  static IEnumerable<int> Nums(object o) { return o == null ? new int[0] : Regex.Matches(Str(o, false, false), @"\d+").Cast<Match>().Select(m => int.Parse(m.Value)); }
  static void WorkDone(SortedDictionary<int, SortedDictionary<int, object>> g, Book b, bool d1904) {
    int top = g.Where(r => r.Value.Values.Any(v => Is(v, @"^work carried out"))).Select(r => r.Key).FirstOrDefault(); if (top == 0) return;
    int h = g.Keys.Where(k => k > top && k < top + 4 && g[k].Values.Any(v => Is(v, "^engine$"))).FirstOrDefault(); if (h == 0) return;
    Func<string, int> col = p => g[h].Where(k => Is(k.Value, p)).Select(k => k.Key).FirstOrDefault();
    int cd = col("^date"), ce = col("^engine"), ch = col("^hours"), cs = col("^service"), cc = col("^comment"); Work last = null;
    foreach (var r in g.Where(k => k.Key > h)) {
      string text = cc == 0 ? "" : string.Join(" ", r.Value.Where(k => k.Key >= cc).Select(k => Str(k.Value, d1904, true)).ToArray());
      var who = Nums(At(g, r.Key, ce)).ToList(); if (who.Count == 0) { if (last != null && text != "" && At(g, r.Key, cd) == null) last.Text += " " + text; continue; }
      last = new Work { D = Date(At(g, r.Key, cd), d1904), When = Str(At(g, r.Key, cd), d1904, true), Hours = Str(At(g, r.Key, ch), d1904, false), Service = Str(At(g, r.Key, cs), d1904, false), Text = text };
      foreach (var e in b.Engines.Where(e => who.Contains(e.No))) e.Works.Add(last);
    }
  }
  static void Schedule(SortedDictionary<int, SortedDictionary<int, object>> g, Book b) {
    List<Job> now = null; foreach (var r in g) { var a = At(g, r.Key, 1); var m = a is string ? Regex.Match((string)a, @"^(\d+)\s*hour", RegexOptions.IgnoreCase) : null; if (m != null && m.Success) { b.Jobs[int.Parse(m.Groups[1].Value)] = now = new List<Job>(); continue; }
      var t = At(g, r.Key, 2) as string; if (now != null && a is double && t != null) now.Add(new Job { No = Str(a, false, false), Text = Regex.Replace(t, @"\s+", " ") }); }
    b.JobsFromExcel = b.Jobs.Count > 0;
  }
  /// ServiceJobs.txt next to the program goes before the sheet in the workbook.
  public static void JobFile(string file, Book b) {
    if (!File.Exists(file)) return; var all = new Dictionary<int, List<Job>>(); List<Job> now = null;
    foreach (var raw in File.ReadAllLines(file)) { var l = raw.Trim(); if (l == "" || l[0] == '#') continue; var m = Regex.Match(l, @"^\[\s*(\d+)\s*\]$"); if (m.Success) { all[int.Parse(m.Groups[1].Value)] = now = new List<Job>(); continue; }
      if (now == null) continue; m = Regex.Match(l, @"^(\d+)\s*[.)]\s*(.+)$"); now.Add(new Job { No = m.Success ? m.Groups[1].Value : "", Text = m.Success ? m.Groups[2].Value : l }); }
    if (all.Count > 0) { b.Jobs = all; b.JobsFromExcel = false; }
  }
  static void Other(SortedDictionary<int, SortedDictionary<int, object>> g, Book b, bool d1904) {
    foreach (var r in g) { var d = At(g, r.Key, 4) as string; if (d == null || Is(d, "^description$")) continue; var who = Nums(At(g, r.Key, 1)).ToList();
      foreach (var e in b.Engines.Where(e => who.Contains(e.No))) e.Older.Add(new Work { D = Date(At(g, r.Key, 3), d1904), When = Str(At(g, r.Key, 3), d1904, true), Hours = Str(At(g, r.Key, 2), d1904, false), Service = "", Text = d }); }
    // Side tables: a title, a row with engine numbers, a row with dates under them.
    foreach (var r in g) {
      var c1 = r.Value.Where(k => k.Key > 4 && k.Value is double && (double)k.Value == 1).Select(k => k.Key).FirstOrDefault(); if (c1 == 0 || !(At(g, r.Key, c1 + 1) is double) || (double)At(g, r.Key, c1 + 1) != 2) continue;
      string title = null; for (int q = r.Key - 1; q >= r.Key - 3 && title == null; q--) title = At(g, q, c1) as string; if (title == null) continue;
      foreach (var e in b.Engines) { var c = r.Value.Where(k => k.Key >= c1 && k.Value is double && (double)k.Value == e.No).Select(k => k.Key).FirstOrDefault(); var v = c == 0 ? null : At(g, r.Key + 1, c) as double?; if (v > 30000) e.Older.Add(new Work { D = Day(v.Value, d1904), When = Day(v.Value, d1904).ToString("d MMM yyyy", Inv), Hours = "", Service = "", Text = title }); }
    }
  }
  static DateTime? NameDate(string n) {
    var m = Regex.Match(n, @"(?<y>20\d\d)[.\-_ ]?(?<m>\d\d)[.\-_ ]?(?<d>\d\d)"); if (!m.Success) m = Regex.Match(n, @"(?<d>\d\d)[.\-_ ](?<m>\d\d)[.\-_ ](?<y>20\d\d)");
    if (!m.Success) return null; try { return new DateTime(int.Parse(m.Groups["y"].Value), int.Parse(m.Groups["m"].Value), int.Parse(m.Groups["d"].Value)); } catch { return null; }
  }
  static void Scan(string dir, int depth, List<string> o) {
    o.AddRange(Directory.GetFiles(dir).Where(f => Regex.IsMatch(f, @"\.xls[xm]$", RegexOptions.IgnoreCase) && !Path.GetFileName(f).StartsWith("~$")));
    if (depth > 0) foreach (var d in Directory.GetDirectories(dir)) try { Scan(d, depth - 1, o); } catch { }
  }
  /// Newest first: by the date in the name when every file has one, otherwise by the time it was saved.
  static List<string> All(string path) {
    if (!Directory.Exists(path)) throw new Exception("Folder or file not found. Check the network or the path in Settings");
    var all = new List<string>(); Scan(path, 3, all);
    var own = all.Where(f => Regex.IsMatch(Path.GetFileName(f), @"engine[\s_.\-]*hours", RegexOptions.IgnoreCase)).ToList(); if (own.Count > 0) all = own;
    if (all.Count == 0) throw new Exception("No .xlsx files in this folder");
    return all;
  }
  public static List<string> Newest(string path) {
    if (File.Exists(path)) return new List<string> { path };
    var all = All(path); bool dated = all.All(f => NameDate(Path.GetFileName(f)) != null);
    return (dated ? all.OrderByDescending(f => NameDate(Path.GetFileName(f))).ThenByDescending(File.GetLastWriteTimeUtc) : all.OrderByDescending(File.GetLastWriteTimeUtc)).Take(5).ToList();
  }
  public static Book Load(string path, out string warn) {
    warn = null; string first = null;
    foreach (var f in Newest(path)) try { var b = Read(f); if (first != null) warn = "Newest file not readable, showing the one before"; return b; }
      catch (Exception e) { if (first == null) first = Path.GetFileName(f) + ": " + e.Message; }
    throw new Exception("Cannot read " + first);
  }
  static readonly Dictionary<string, Book> cache = new Dictionary<string, Book>();
  static string Id(Work w) { return (w.D == null ? w.When : w.D.Value.ToString("yyyyMMdd", Inv)) + "|" + w.Hours + "|" + w.Service; }
  /// Adds the work of the last 12 months: the newest file of every earlier month holds that month's list.
  public static void History(string path, Book b) {
    DateTime from = DateTime.Today.AddYears(-1), now = b.Date ?? DateTime.Today; var found = new List<Book>();
    if (Directory.Exists(path)) try {
      Func<string, DateTime> day = f => NameDate(Path.GetFileName(f)) ?? File.GetLastWriteTime(f).Date;
      var months = All(path).Select(f => new { f, d = day(f) }).Where(q => q.d >= from && new DateTime(q.d.Year, q.d.Month, 1) < new DateTime(now.Year, now.Month, 1)).GroupBy(q => q.d.Year * 100 + q.d.Month);
      foreach (var m in months) foreach (var q in m.OrderByDescending(k => k.d).ThenByDescending(k => k.f).Take(3)) {
        string id = q.f + File.GetLastWriteTimeUtc(q.f).Ticks; Book o; if (!cache.TryGetValue(id, out o)) try { o = Read(q.f); cache[id] = o; } catch { continue; } found.Add(o); break; }
    } catch { }
    foreach (var e in b.Engines) {
      var list = e.Older.Concat(found.SelectMany(o => o.Engines.Where(k => k.No == e.No).SelectMany(k => k.Works))).Where(w => w.D >= from && w.D <= DateTime.Today.AddDays(1));
      var seen = new HashSet<string>(e.Works.Select(Id)); e.Older = list.Where(w => w.Service == "" || seen.Add(Id(w))).OrderByDescending(w => w.D).ToList();
    }
  }
  /// 0 fine, 1 close, 2 overdue. Days at 24 running hours: 4 for 250-1000 h, 14 for 2000 h, 100 for the big ones.
  public static int Level(Service s) { double d = s.Interval <= 1000 ? 4 : s.Interval <= 2000 ? 14 : 100; return s.Left < 0 ? 2 : s.Left <= d * 24 ? 1 : 0; }
  /// The nearest service and every other one due within 50 hours of it.
  public static List<Service> Group(Engine e) { var k = e.Known; return k.Where(s => s.Left - k[0].Left <= 50).OrderBy(s => s.Interval).ToList(); }
}
