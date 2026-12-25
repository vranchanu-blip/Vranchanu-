using System; using System.Collections.Generic; using System.Drawing; using System.Drawing.Drawing2D; using System.Drawing.Imaging; using System.Drawing.Text; using System.Globalization; using System.IO; using System.Linq;
using System.Runtime.InteropServices; using System.Runtime.Versioning; using System.Reflection; using System.Threading; using System.Windows.Forms; using Microsoft.Win32;
[assembly: TargetFramework(".NETFramework,Version=v4.6.1")] [assembly: AssemblyTitle("Engine Hours Widget")] [assembly: AssemblyProduct("Engine Hours Widget")] [assembly: AssemblyVersion("2.0.0.0")]
static class Cfg {
  static readonly string Dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "EngineHoursWidget"), F = Path.Combine(Dir, "settings2.txt");
  static readonly Dictionary<string, string> D = new Dictionary<string, string>();
  static Cfg() { try { foreach (var l in File.ReadAllLines(F)) { int i = l.IndexOf('='); if (i > 0) D[l.Substring(0, i)] = l.Substring(i + 1); } } catch { } }
  public static string Get(string k, string d = "") { string v; return D.TryGetValue(k, out v) ? v : d; }
  public static int Int(string k, int d) { int v; return int.TryParse(Get(k), out v) ? v : d; }
  public static double Dbl(string k, double d) { double v; return double.TryParse(Get(k), NumberStyles.Float, CultureInfo.InvariantCulture, out v) ? v : d; }
  public static void Set(string k, object v) { D[k] = Convert.ToString(v, CultureInfo.InvariantCulture); }
  public static void Save() { try { Directory.CreateDirectory(Dir); File.WriteAllLines(F, D.Select(x => x.Key + "=" + x.Value).ToArray()); } catch { } }
  public static void Log(Exception e) { try { Directory.CreateDirectory(Dir); string f = Path.Combine(Dir, "error.txt"); if (File.Exists(f) && new FileInfo(f).Length > 200000) File.Delete(f); File.AppendAllText(f, DateTime.Now.ToString("s") + " " + e + "\r\n\r\n"); } catch { } }
}
static class Win {
  [StructLayout(LayoutKind.Sequential)] struct PT { public int X, Y; } [StructLayout(LayoutKind.Sequential)] struct SZ { public int W, H; }
  [StructLayout(LayoutKind.Sequential, Pack = 1)] struct BF { public byte Op, Flags, Alpha, Format; }
  [DllImport("user32.dll", SetLastError = true)] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr dst, ref PT p, ref SZ s, IntPtr src, ref PT sp, int key, ref BF b, int flags);
  [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h); [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
  [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc); [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
  [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o); [DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr o);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int t, uint flags);
  delegate bool Each(IntPtr h, IntPtr p); [StructLayout(LayoutKind.Sequential)] struct RC { public int L, T, R, B; }
  [DllImport("user32.dll")] static extern bool EnumWindows(Each f, IntPtr p); [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h); [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RC r);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n); [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int i); [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  static bool Desk(IntPtr h) { var b = new System.Text.StringBuilder(64); GetClassName(h, b, 64); string c = b.ToString(); return c == "Progman" || c == "WorkerW"; }
  static bool Topmost(IntPtr h) { return (GetWindowLong(h, -20) & 8) != 0; }
  public static bool IsDesk(IntPtr h) { return h == IntPtr.Zero || Desk(h); }
  /// Keeps a window directly above the desktop: under every document, but still there after Win+D.
  public static void OnDesktop(IntPtr h) {
    if (!Real) return; const uint Quiet = 0x13; // no move, no size, no activation
    IntPtr prev = IntPtr.Zero, desk = IntPtr.Zero; bool below = false, between = false, seen = false;
    EnumWindows((w, p) => {
      if (w == h) { seen = true; between = false; return true; }
      RC q; if (IsWindowVisible(w) && Desk(w) && GetWindowRect(w, out q) && q.R - q.L > 500 && q.B - q.T > 300) { desk = w; below = !seen; return false; }
      if (IsWindowVisible(w)) between = true; prev = w; return true; }, IntPtr.Zero);
    if (desk == IntPtr.Zero) { SetWindowPos(h, new IntPtr(1), 0, 0, 0, 0, Quiet); return; }
    if (Topmost(h) && !Topmost(desk)) { SetWindowPos(h, new IntPtr(-2), 0, 0, 0, 0, Quiet); return; } // next tick sinks it
    if (below || between) SetWindowPos(h, prev, 0, 0, 0, 0, Quiet); // prev == 0 means the very top, right over a raised desktop
  }
  public static readonly bool Real = Environment.OSVersion.Platform == PlatformID.Win32NT;
  public static void Push(IntPtr wnd, IntPtr hbmp, Size z, Point at) {
    IntPtr scr = GetDC(IntPtr.Zero), mem = CreateCompatibleDC(scr), old = SelectObject(mem, hbmp);
    try { var p = new PT { X = at.X, Y = at.Y }; var s = new SZ { W = z.Width, H = z.Height }; var o = new PT(); var b = new BF { Op = 0, Flags = 0, Alpha = 255, Format = 1 }; UpdateLayeredWindow(wnd, scr, ref p, ref s, mem, ref o, 0, ref b, 2); }
    finally { SelectObject(mem, old); DeleteDC(mem); ReleaseDC(IntPtr.Zero, scr); }
  }
}
/// Borderless window drawn with per-pixel transparency.
class Glass : Form {
  readonly List<IntPtr> frames = new List<IntPtr>(); List<Bitmap> plain = new List<Bitmap>(); Size size; int cur;
  protected override bool ShowWithoutActivation { get { return true; } }
  protected override CreateParams CreateParams { get { var p = base.CreateParams; p.ExStyle |= 0x80 | (top ? 0x8 : 0x08000000) | (Win.Real ? 0x80000 : 0); return p; } }
  readonly bool top; public Glass(bool top) { this.top = top; FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = top; StartPosition = FormStartPosition.Manual; AutoScaleMode = AutoScaleMode.None; if (!Win.Real) { DoubleBuffered = true; BackColor = Color.FromArgb(150, 190, 205); } }
  public int Frames { get { return Win.Real ? frames.Count : plain.Count; } }
  public void Show(List<Bitmap> b, Point at) {
    Free(); size = b[0].Size; cur = 0; if (Win.Real) foreach (var x in b) { frames.Add(x.GetHbitmap(Color.FromArgb(0))); x.Dispose(); } else plain = b; Bounds = new Rectangle(at, size); Frame(0);
  }
  public void Frame(int i) { if (i >= Frames) return; cur = i; if (Win.Real) Win.Push(Handle, frames[i], size, Location); else Invalidate(); }
  Bitmap live;
  /// One frame of the click animation, shown instead of the stored picture. null returns to the stored one.
  public void Live(Bitmap b) {
    if (b == null) { if (live != null) { live.Dispose(); live = null; } Frame(Math.Min(cur, Math.Max(0, Frames - 1))); return; }
    if (Win.Real) { var h = b.GetHbitmap(Color.FromArgb(0)); try { Win.Push(Handle, h, b.Size, Location); } finally { Win.DeleteObject(h); b.Dispose(); } } else { if (live != null) live.Dispose(); live = b; Invalidate(); }
  }
  void Free() { foreach (var h in frames) Win.DeleteObject(h); frames.Clear(); foreach (var p in plain) p.Dispose(); plain = new List<Bitmap>(); }
  protected override void OnPaint(PaintEventArgs e) { if (!Win.Real && cur < plain.Count) e.Graphics.DrawImageUnscaled(live ?? plain[cur], 0, 0); }
  protected override void OnVisibleChanged(EventArgs e) { base.OnVisibleChanged(e); if (Visible) Frame(cur); }
  public void OnTop() { if (Win.Real && Visible) Win.SetWindowPos(Handle, new IntPtr(-1), 0, 0, 0, 0, 0x13); }
  protected override void Dispose(bool d) { Free(); base.Dispose(d); }
}
static class Art {
  public static readonly CultureInfo En = CultureInfo.InvariantCulture;
  public static readonly Color Green = Color.FromArgb(95, 227, 154), Amber = Color.FromArgb(255, 210, 94), Red = Color.FromArgb(255, 60, 50), Soft = Color.FromArgb(188, 203, 224), RedText = Color.FromArgb(255, 142, 132);
  static readonly string Fam = new[] { "Segoe UI", "Inter" }.FirstOrDefault(n => FontFamily.Families.Any(f => f.Name == n)), Semi = new[] { "Segoe UI Semibold", "Inter" }.FirstOrDefault(n => FontFamily.Families.Any(f => f.Name == n));
  public static Font Font(float px, bool bold) { return new Font(bold ? Semi ?? "Arial" : Fam ?? "Arial", px, bold && Semi != "Segoe UI Semibold" ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel); }
  static readonly StringFormat Fmt = new StringFormat(StringFormat.GenericTypographic) { FormatFlags = StringFormat.GenericTypographic.FormatFlags | StringFormatFlags.MeasureTrailingSpaces };
  public static void Setup(Graphics g) { g.SmoothingMode = SmoothingMode.AntiAlias; g.PixelOffsetMode = PixelOffsetMode.HighQuality; g.TextRenderingHint = TextRenderingHint.AntiAlias; g.InterpolationMode = InterpolationMode.HighQualityBicubic; }
  public static float Wide(Graphics g, string s, float px, bool b) { using (var f = Font(px, b)) return g.MeasureString(s, f, 99999, Fmt).Width; }
  /// align: 0 left, .5 centre, 1 right. y is the middle of the line.
  public static void Text(Graphics g, string s, float px, bool b, Color c, float x, float y, float align = 0, bool shade = false) {
    using (var f = Font(px, b)) { var z = g.MeasureString(s, f, 99999, Fmt); float l = x - z.Width * align, t = y - z.Height / 2;
      if (shade) for (int i = 3; i >= 1; i--) using (var k = new SolidBrush(Color.FromArgb(44, 0, 10, 40))) for (int a = 0; a < 6; a++) g.DrawString(s, f, k, l + (float)Math.Cos(a * 1.0472) * i * px * .022f, t + px * .045f + (float)Math.Sin(a * 1.0472) * i * px * .022f, Fmt);
      using (var k = new SolidBrush(c)) g.DrawString(s, f, k, l, t, Fmt); }
  }
  public static GraphicsPath Round(RectangleF r, float q) { var p = new GraphicsPath(); q = Math.Min(q, Math.Min(r.Width, r.Height)); p.AddArc(r.X, r.Y, q, q, 180, 90); p.AddArc(r.Right - q, r.Y, q, q, 270, 90); p.AddArc(r.Right - q, r.Bottom - q, q, q, 0, 90); p.AddArc(r.X, r.Bottom - q, q, q, 90, 90); p.CloseFigure(); return p; }
  public static void Icon(Graphics g, float cx, float cy, float s, Color c, float bold = 1.9f) {
    float k = s / 24; Func<float, float, PointF> P = (x, y) => new PointF(cx + (x - 12) * k, cy + (y - 11.8f) * k);
    using (var n = new Pen(c, bold * k) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round }) {
      g.DrawLine(n, P(3, 10), P(3, 16)); g.DrawLine(n, P(12, 5), P(12, 8)); g.DrawLine(n, P(10, 5), P(14, 5)); g.DrawLine(n, P(3, 13), P(6, 13));
      g.DrawPolygon(n, new[] { P(6, 10), P(8, 10), P(10, 8), P(14, 8), P(16, 12), P(18, 12), P(18, 10), P(20.3f, 10), P(21, 10.7f), P(21, 17.3f), P(20.3f, 18), P(18, 18), P(18, 16), P(15, 16), P(15, 19), P(9.8f, 19), P(8, 16), P(6, 16) }); }
  }
  // Soft round light or shadow, alpha given from the centre outwards. Written pixel by pixel so the edge stays clean.
  static void Halo(Graphics g, float cx, float cy, float r, Color c, params float[] stops) {
    int n = (int)Math.Ceiling(r) * 2 + 2; var px = new int[n * n]; float m = n / 2f;
    for (int y = 0; y < n; y++) for (int x = 0; x < n; x++) { double q = Math.Sqrt((x + .5 - m) * (x + .5 - m) + (y + .5 - m) * (y + .5 - m)) / r; if (q >= 1) continue; q *= stops.Length - 1; int i = (int)q; double a = stops[i] + (stops[i + 1] - stops[i]) * (q - i), k = a / 255; px[y * n + x] = (int)a << 24 | (int)(c.R * k) << 16 | (int)(c.G * k) << 8 | (int)(c.B * k); }
    using (var b = new Bitmap(n, n, PixelFormat.Format32bppPArgb)) { var d = b.LockBits(new Rectangle(0, 0, n, n), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb); Marshal.Copy(px, 0, d.Scan0, px.Length); b.UnlockBits(d); g.DrawImage(b, new RectangleF(cx - m, cy - m, n, n), new RectangleF(0, 0, n, n), GraphicsUnit.Pixel); }
  }
  public static string N(double v) { return Math.Round(v).ToString("#,0", En).Replace(",", " "); }
  public static void Ball(Graphics g, Engine e, float cx, float cy, float d, float glow, float wave = 0, float time = 0, float ring = 0) {
    float r = d / 2, x = cx - r, y = cy - r; var k = e.Known; int lv = k.Count == 0 ? 1 : Reader.Level(k[0]) == 2 ? 2 : Reader.Group(e).Max(s => Reader.Level(s)); bool red = lv == 2;
    if (red) { float o = r * 1.42f; Func<float, float> a = v => v * (.45f + .55f * glow); Halo(g, cx, cy, o, Color.FromArgb(255, 45, 35), a(255), a(255), a(255), a(255), a(255), a(255), a(255), a(235), a(125), a(48), 0); }
    else Halo(g, cx + r * .05f, cy + r * .17f, r * 1.16f, Color.FromArgb(5, 14, 38), 135, 135, 135, 135, 135, 130, 112, 70, 26, 0);
    using (var b = new SolidBrush(Color.FromArgb(red ? 165 : lv == 1 ? 186 : 92, red ? Color.FromArgb(190, 10, 14) : lv == 1 ? Color.FromArgb(255, 172, 0) : Color.FromArgb(8, 60, 82)))) g.FillEllipse(b, x, y, d, d);
    var box = new RectangleF(x, y, d, d);
    using (var b = new LinearGradientBrush(new RectangleF(x - 1, y - 1, d + 2, d + 2), Color.White, Color.White, 70f)) { b.InterpolationColors = new ColorBlend(3) { Colors = new[] { Color.FromArgb(87, 255, 255, 255), Color.FromArgb(26, 255, 255, 255), Color.FromArgb(42, 255, 255, 255) }, Positions = new[] { 0, .45f, 1f } }; g.FillEllipse(b, box); }
    double part = k.Count == 0 ? 0 : red ? 1 : Math.Max(.09, Math.Min(1, k[0].Left.Value / k[0].Interval));
    Color c1 = red ? Color.FromArgb(150, 255, 70, 58) : lv == 1 ? Color.FromArgb(205, 255, 214, 60) : Color.FromArgb(150, 40, 222, 122); Color c2 = red ? Color.FromArgb(225, 214, 14, 14) : lv == 1 ? Color.FromArgb(225, 255, 190, 20) : Color.FromArgb(215, 6, 150, 84);
    if (k.Count > 0 && wave > 0) Waves(g, cx, cy, r - d * .012f, d, Math.Min((float)part, 1 - wave * 1.9f), wave * d, time, c1, c2);
    if (k.Count > 0 && wave > 0 && part > .75) Waves(g, cx, cy, r - d * .012f, d, .36f, Math.Min(.05f, wave * 1.5f) * d, time * .8f, Color.FromArgb(46, 255, 255, 255), Color.FromArgb(46, 255, 255, 255), false);
    if (k.Count > 0 && wave <= 0) using (var p = new GraphicsPath()) {
      float inn = r - d * .012f; if (part >= .995) p.AddEllipse(cx - inn, cy - inn, inn * 2, inn * 2);
      else { double h = (r - part * d) / inn; h = Math.Max(-1, Math.Min(1, h)); float a = (float)(Math.Asin(h) * 180 / Math.PI); p.AddArc(cx - inn, cy - inn, inn * 2, inn * 2, a, 180 - 2 * a); p.CloseFigure(); }
      using (var b = Liquid(cy, d, c1, c2)) g.FillPath(b, p);
    }
    // depth of the glass: shade just inside the rim, light gathered at the bottom, bright edge, window reflections
    Color deep = red ? Color.FromArgb(110, 0, 0) : lv == 1 ? Color.FromArgb(140, 74, 0) : Color.FromArgb(0, 52, 60);
    if (k.Count > 0 && wave <= 0) Surface(g, cx, cy, r - d * .012f, part, c1);
    Halo(g, cx, cy, r, deep, 0, 0, 0, 0, 0, 0, 0, 0, 20, 62, 120); Volume(g, cx, cy, r, deep, lv == 1 ? .82f : 1);
    Halo(g, cx + d * .06f, cy + d * .28f, d * .2f, Color.White, 70, 64, 46, 28, 10, 0);
    Crescent(g, cx, cy, r * .9f, r * .17f, 164, 236, 170); Crescent(g, cx, cy, r * .91f, r * .08f, 18, 66, 150);
    using (var n = new Pen(Color.FromArgb(215, 255, 255, 255), Math.Max(1.2f, d * .015f))) g.DrawEllipse(n, x + d * .01f, y + d * .01f, d * .98f, d * .98f);
    using (var n = new Pen(Color.FromArgb(70, deep), Math.Max(1f, d * .008f))) g.DrawEllipse(n, x - d * .002f, y - d * .002f, d * 1.004f, d * 1.004f);
    if (ring > 0) { // a light ring draws itself around the chosen ball
      // Drawn as a line through points: DrawArc fails in Windows ("Out of memory") when the arc is very short.
      float o = r + d * .035f; int n0 = (int)(Math.Min(1, ring) * 90); if (n0 >= 2) { var q = Enumerable.Range(0, n0 + 1).Select(i => new PointF(cx + o * (float)Math.Sin(i * Math.PI / 45), cy - o * (float)Math.Cos(i * Math.PI / 45))).ToArray();
        using (var n = new Pen(Color.FromArgb(95, 90, 185, 255), d * .085f) { LineJoin = LineJoin.Round }) g.DrawLines(n, q); using (var n = new Pen(Color.FromArgb(22, 112, 245), d * .036f) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round }) g.DrawLines(n, q); } }
    // engine plate: dark, so the number reads on any colour of glass
    float nf = d * .29f, iw = d * .29f, tw = Wide(g, e.No > 9 ? "88" : "8", nf, true), pad = d * .1f, gap = d * .055f, pw = pad * 2 + iw + gap + tw, ph = d * .32f, top = y + d * .1f; if (d > 0) { var pr = new RectangleF(cx - pw / 2, top - ph / 2, pw, ph); using (var p = Round(new RectangleF(pr.X, pr.Y + ph * .1f, pw, ph), ph)) using (var b = new SolidBrush(Color.FromArgb(120, 0, 8, 26))) g.FillPath(b, p); Pill(g, pr, ph, 214); using (var p = Round(new RectangleF(pr.X + ph * .12f, pr.Y + ph * .06f, pw - ph * .24f, ph * .46f), ph * .46f)) using (var b = new LinearGradientBrush(new RectangleF(pr.X, pr.Y, pw, ph * .56f), Color.FromArgb(120, 255, 255, 255), Color.FromArgb(12, 255, 255, 255), 90f)) g.FillPath(b, p);
      Icon(g, cx - pw / 2 + pad + iw / 2, top, iw, Color.FromArgb(142, 208, 255), 2.3f); Text(g, e.No.ToString(), nf, true, Color.White, cx + pw / 2 - pad - tw / 2, top - d * .004f, .5f, true); }
    if (k.Count == 0) { Text(g, "no data", d * .16f, true, Color.White, cx, cy + d * .12f, .5f, true); return; }
    string s1 = N(Math.Abs(k[0].Left.Value)); float px = d * .37f, w1; string like = new string('8', Math.Max(3, s1.Length)); while (Wide(g, like, px, true) + d * .02f + Wide(g, "h", px * .45f, true) > d * .8f) px *= .97f; w1 = Wide(g, s1, px, true) + d * .02f + Wide(g, "h", px * .45f, true);
    float my = red ? cy + d * .04f : cy + d * .11f; Text(g, s1, px, true, Color.White, cx - w1 / 2, my, 0, true); Text(g, "h", px * .45f, true, Color.White, cx + w1 / 2, my + px * .2f, 1, true);
    if (red) Text(g, "overdue", d * .135f, true, Color.White, cx, cy + d * .285f, .5f, true);
  }
  /// Real ball lighting, pixel by pixel: one lamp at the upper left, shade on the far side, light bounced back along the lower right edge.
  static void Volume(Graphics g, float cx, float cy, float r, Color deep, float power) {
    int n = (int)Math.Ceiling(r) * 2 + 2; var px = new int[n * n]; double m = n / 2.0, lx = -.46, ly = -.60, lz = .655, hx = -.253, hy = -.330, hz = .909;
    for (int y = 0; y < n; y++) for (int x = 0; x < n; x++) {
      double u = (x + .5 - m) / r, v = (y + .5 - m) / r, q = u * u + v * v; if (q >= 1) continue; double z = Math.Sqrt(1 - q), dif = u * lx + v * ly + z * lz, edge = Math.Min(1, (1 - Math.Sqrt(q)) * r);
      double dark = Math.Max(0, Math.Min(1, (.60 - dif) * 1.02)); dark = dark * dark * (3 - 2 * dark) * .80 * power;
      double lit = Math.Max(0, dif - .70) * .85 + Math.Pow(1 - z, 2.4) * Math.Max(0, u * .55 + v * .80) * .95 + Math.Pow(Math.Max(0, u * hx + v * hy + z * hz), 90) * .95; lit = Math.Min(.96, lit);
      double a = (lit + dark * (1 - lit)) * edge, w = lit * edge, k = dark * (1 - lit) * edge; px[y * n + x] = (int)(a * 255) << 24 | (int)(255 * w + deep.R * k) << 16 | (int)(255 * w + deep.G * k) << 8 | (int)(255 * w + deep.B * k); }
    using (var b = new Bitmap(n, n, PixelFormat.Format32bppPArgb)) { var d = b.LockBits(new Rectangle(0, 0, n, n), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb); Marshal.Copy(px, 0, d.Scan0, px.Length); b.UnlockBits(d); g.DrawImage(b, new RectangleF((float)(cx - m), (float)(cy - m), n, n), new RectangleF(0, 0, n, n), GraphicsUnit.Pixel); }
  }
  /// The liquid's surface seen slightly from above.
  static void Surface(Graphics g, float cx, float cy, float r, double part, Color c) { double h = 2 * part - 1, w = Math.Sqrt(Math.Max(0, 1 - h * h)) * r; if (w < r * .3 || part > .93) return; float y = (float)(cy - h * r), e = (float)w * .17f; using (var b = new LinearGradientBrush(new RectangleF(cx - (float)w - 1, y - e - 1, (float)w * 2 + 2, e * 2 + 2), Color.FromArgb(215, Mix(c, Color.White, .06f)), Color.FromArgb(225, Mix(c, Color.White, .4f)), 90f)) g.FillEllipse(b, cx - (float)w, y - e, (float)w * 2, e * 2); }
  static Color Mix(Color a, Color b, float t) { return Color.FromArgb((int)(a.R + (b.R - a.R) * t), (int)(a.G + (b.G - a.G) * t), (int)(a.B + (b.B - a.B) * t)); }
  static Brush Liquid(float cy, float d, Color top, Color bottom) { return new LinearGradientBrush(new RectangleF(0, cy - d / 2 - 1, 10, d + 2), top, bottom, 90f); }
  /// Curved reflection along the inside of the glass, thickest in the middle. Angles in degrees, clockwise from the right.
  static void Crescent(Graphics g, float cx, float cy, float r, float thick, float a0, float a1, int alpha) {
    var o = new List<PointF>(); var q = new List<PointF>(); for (int i = 0; i <= 28; i++) { double t = i / 28.0, a = (a0 + (a1 - a0) * t) * Math.PI / 180, k = r - thick * Math.Pow(Math.Sin(t * Math.PI), .8); o.Add(new PointF(cx + r * (float)Math.Cos(a), cy + r * (float)Math.Sin(a))); q.Add(new PointF(cx + (float)(k * Math.Cos(a)), cy + (float)(k * Math.Sin(a)))); }
    q.Reverse(); using (var b = new LinearGradientBrush(new RectangleF(cx - r - 1, cy - r - 1, 2 * r + 2, 2 * r + 2), Color.FromArgb(alpha, 255, 255, 255), Color.FromArgb(alpha / 4, 255, 255, 255), a0 > 90 ? 60f : 240f)) g.FillPolygon(b, o.Concat(q).ToArray());
  }
  /// Two damped sine waves across the glass, the back one lighter, with a thin bright surface line.
  static void Waves(Graphics g, float cx, float cy, float r, float d, float part, float amp, float t, Color c1, Color c2, bool line = true) {
    float lvl = cy + r - Math.Max(.1f, part) * 2 * r;
    if (line) Surface(g, cx, cy, r, (cy + r - lvl) / (2 * r), c1);
    for (int w = 0; w < 2; w++) {
      var up = new List<PointF>(); var low = new List<PointF>(); float ph = w == 0 ? 2.1f : 0, dir = w == 0 ? -1 : 1;
      for (int i = 0; i <= 72; i++) { float u = -1 + i / 36f, h = (float)Math.Sqrt(Math.Max(0, 1 - u * u)) * r, y = lvl + amp * (float)(Math.Sin(u * 4.2 + dir * t * 4.4 + ph) * .72 + Math.Sin(u * 7.1 - dir * t * 3.1 + ph) * .28) - (w == 0 ? amp * .55f : 0); y = Math.Max(y, cy - h); if (y >= cy + h) continue; up.Add(new PointF(cx + u * r, y)); low.Add(new PointF(cx + u * r, cy + h)); }
      if (up.Count < 3) continue; low.Reverse(); using (var b = Liquid(cy, d, Color.FromArgb(w == 0 ? c1.A / 2 : c1.A, c1), Color.FromArgb(w == 0 ? c2.A / 3 : c2.A, c2))) g.FillPolygon(b, up.Concat(low).ToArray());
      if (w == 1 && line) using (var n = new Pen(Color.FromArgb(170, 255, 255, 255), d * .013f) { LineJoin = LineJoin.Round }) g.DrawLines(n, up.ToArray());
    }
  }
  // ---------------- square glass tiles ----------------
  static readonly Dictionary<string, Bitmap> kept = new Dictionary<string, Bitmap>();
  static void Pixels(Graphics g, RectangleF area, string key, Func<double, double, double[]> f) { // f: screen x, y -> premultiplied r, g, b, a in 0..1, or null
    int x0 = (int)Math.Floor(area.X), y0 = (int)Math.Floor(area.Y), w = (int)Math.Ceiling(area.Right) - x0, h = (int)Math.Ceiling(area.Bottom) - y0; if (w < 1 || h < 1) return; key += string.Format(En, "|{0:0.00}|{1:0.00}|{2:0.00}", area.X, area.Y, area.Width); Bitmap b;
    if (!kept.TryGetValue(key, out b)) {
      var px = new int[w * h]; for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { var c = f(x0 + x + .5, y0 + y + .5); if (c == null) continue; double a = Math.Max(0, Math.Min(1, c[3])); int i = (int)(a * 255); px[y * w + x] = i << 24 | To(c[0], i) << 16 | To(c[1], i) << 8 | To(c[2], i); }
      b = new Bitmap(w, h, PixelFormat.Format32bppPArgb); var d = b.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb); Marshal.Copy(px, 0, d.Scan0, px.Length); b.UnlockBits(d);
      if (kept.Count >= 60) { foreach (var o in kept.Values) o.Dispose(); kept.Clear(); } kept[key] = b; }
    g.DrawImage(b, new RectangleF(x0, y0, w, h), new RectangleF(0, 0, w, h), GraphicsUnit.Pixel);
  }
  static int To(double v, int max) { int i = (int)(v * 255); return i < 0 ? 0 : i > max ? max : i; }
  /// Distance to the edge of a rounded square (negative inside) and the direction of the edge.
  static double Edge(double x, double y, RectangleF t, double rad, out double nx, out double ny) {
    double cx = t.X + t.Width / 2, cy = t.Y + t.Height / 2, ax = Math.Abs(x - cx) - t.Width / 2 + rad, ay = Math.Abs(y - cy) - t.Height / 2 + rad, sx = x < cx ? -1 : 1, sy = y < cy ? -1 : 1;
    if (ax > 0 && ay > 0) { double l = Math.Sqrt(ax * ax + ay * ay); nx = ax / l * sx; ny = ay / l * sy; return l - rad; } if (ax > ay) { nx = sx; ny = 0; return ax - rad; } nx = 0; ny = sy; return ay - rad;
  }
  static void Soft_(Graphics g, RectangleF t, double rad, double spread, double dx, double dy, Color c, double power) { // soft shadow or glow around the tile
    var m = new RectangleF(t.X + (float)dx, t.Y + (float)dy, t.Width, t.Height); var area = RectangleF.Inflate(m, (float)spread, (float)spread);
    Pixels(g, area, "s" + c.ToArgb() + power.ToString("0.00", En), (x, y) => { double nx, ny, e = Edge(x, y, m, rad, out nx, out ny); if (e >= spread) return null; double k = e <= 0 ? 1 : 1 - e / spread; double a = power * k * k * (e <= 0 ? 1 : 1), z = a / 255; return new[] { c.R * z, c.G * z, c.B * z, a }; }); }
  public static float TileText(Graphics g, List<Engine> en, Book b, float fs) { return en.Count == 0 ? 0 : en.SelectMany(e => Caption(e, b)).Max(q => Wide(g, q.S, fs, q.B)); }
  public static void Tile(Graphics g, Engine e, Book bk, RectangleF t, float fs, float glow, bool dim, float wave = 0, float time = 0, float ring = 0) {
    float T = t.Width, rad = T * .15f; var k = e.Known; int lv = k.Count == 0 ? 1 : Reader.Level(k[0]) == 2 ? 2 : Reader.Group(e).Max(s => Reader.Level(s)); bool red = lv == 2;
    Color c1 = red ? Color.FromArgb(170, 255, 74, 60) : lv == 1 ? Color.FromArgb(215, 255, 216, 64) : Color.FromArgb(165, 44, 224, 126), c2 = red ? Color.FromArgb(228, 212, 14, 14) : lv == 1 ? Color.FromArgb(228, 255, 186, 16) : Color.FromArgb(220, 6, 150, 84);
    Color body = red ? Color.FromArgb(190, 10, 14) : lv == 1 ? Color.FromArgb(255, 178, 0) : Color.FromArgb(10, 66, 88), deep = red ? Color.FromArgb(96, 0, 0) : lv == 1 ? Color.FromArgb(188, 104, 0) : Color.FromArgb(0, 40, 52); double ba = red ? .72 : lv == 1 ? .84 : .46; if (dim) { body = red ? Color.FromArgb(70, 12, 24) : Color.FromArgb(19, 33, 62); deep = Color.FromArgb(2, 6, 18); ba = .84; }
    if (red) Soft_(g, t, rad, T * .17, 0, 0, Color.FromArgb(255, 45, 35), .55 + .45 * Math.Round(glow * 9) / 9); else Soft_(g, t, rad, T * .1, T * .012, T * .035, Color.FromArgb(5, 14, 38), .5);
    using (var p = Round(t, rad * 2)) using (var b = new SolidBrush(Color.FromArgb((int)(ba * 255), body))) g.FillPath(b, p);
    // liquid lives in the clear part above the text strip, so its level is always in sight
    float strip = 3 * fs * 1.36f + fs * .75f, y1 = t.Bottom - strip, room = y1 - t.Y - T * .03f; double part = k.Count == 0 ? 0 : red ? 1 : Math.Max(.07, Math.Min(1, k[0].Left.Value / k[0].Interval)); float amp = wave * T * .62f; float lvl = y1 - (float)part * room; if (wave > 0) lvl = Math.Max(lvl, t.Y + T * .03f + amp * 1.3f);
    using (var clip = Round(t, rad * 2)) { var old = g.Clip; g.SetClip(clip, CombineMode.Intersect);
      if (k.Count > 0 && !dim) { Func<float, int, float> at = (x, w) => { if (amp <= 0) return lvl; double u = (x - t.X) / T * 2 - 1; int dir = w == 0 ? -1 : 1; return lvl + amp * (float)(Math.Sin(u * 4.4 + dir * time * 4.4 + (w == 0 ? 2.1 : 0)) * .72 + Math.Sin(u * 7.3 - dir * time * 3.1) * .28) - (w == 0 ? T * .022f : 0); };
        bool full = part >= .97 && wave <= 0; for (int w = full ? 1 : 0; w < 2; w++) { var pt = Enumerable.Range(0, 49).Select(i => { float x = t.X - 1 + (T + 2) * i / 48f; return new PointF(x, full ? t.Y - 1 : at(x, w) - (w == 0 && amp <= 0 ? T * .012f : 0)); }).ToList(); var top = pt.ToArray(); pt.Add(new PointF(t.Right + 1, t.Bottom + 1)); pt.Add(new PointF(t.X - 1, t.Bottom + 1));
          Color a1 = w == 0 ? Color.FromArgb(150, Mix(c1, Color.White, .45f)) : c1, a2 = w == 0 ? Color.FromArgb(40, c2) : c2; using (var b = new LinearGradientBrush(new RectangleF(0, t.Y - 2, 10, T + 4), a1, a2, 90f)) g.FillPolygon(b, pt.ToArray());
          if (w == 1 && !full) using (var n = new Pen(Color.FromArgb(150, 255, 255, 255), T * .009f) { LineJoin = LineJoin.Round }) g.DrawLines(n, top); } }
      if (!dim) using (var b = new SolidBrush(Color.FromArgb(200, 17, 30, 56))) g.FillRectangle(b, t.X - 1, y1, T + 2, strip + 2); if (!dim) using (var n = new Pen(Color.FromArgb(105, 255, 255, 255), Math.Max(1, T * .006f))) g.DrawLine(n, t.X, y1, t.Right, y1);
      g.Clip = old; old.Dispose(); }
    // thick bevelled glass: lamp at the upper left, shade at the lower right, sheen over the top
    double bev = T * .085, lx = -.6, ly = -.8;
    Pixels(g, RectangleF.Inflate(t, 1, 1), "g" + deep.ToArgb(), (x, y) => { double nx, ny, q = Edge(x, y, t, rad, out nx, out ny); if (q >= .5) return null; double cov = Math.Min(1, .5 - q), u = Math.Max(0, 1 + q / bev), dot = nx * lx + ny * ly, v = (y - t.Y) / T, h = (x - t.X) / T;
      double lit = Math.Pow(u, 1.7) * Math.Max(0, dot) * .62 + Math.Pow(u, 3) * Math.Max(0, -dot) * .16, dark = Math.Pow(u, 1.5) * Math.Max(0, -dot) * .72 + Math.Max(0, h * .55 + v * .45 - .45) * .34;
      double gx = (h - .5) / .46, gy = (v - .02) / (.235 + .05 * gx * gx); if (q < -T * .028 && v < .3 && Math.Abs(gx) < 1 && gy < 1) lit += .46 * (1 - gy * .85) * Math.Min(1, (-q / T - .028) * 60) * Math.Min(1, (1 - gy) * 7);
      if (q > -T * .013) lit = Math.Max(lit, .80 - .25 * Math.Max(0, -dot)); lit = Math.Min(.95, lit); dark = Math.Min(.85, dark) * (1 - lit); return new[] { (lit + deep.R / 255.0 * dark) * cov, (lit + deep.G / 255.0 * dark) * cov, (lit + deep.B / 255.0 * dark) * cov, (lit + dark) * cov }; });
    if (ring > 0) { float o = T * .032f; var q = RectangleF.Inflate(t, o, o); var pts = Rim(q, rad + o); int n0 = (int)(Math.Min(1, ring) * (pts.Count - 1)); if (n0 >= 3) { var a = pts.Take(n0 + 1).ToArray(); using (var n = new Pen(Color.FromArgb(95, 90, 185, 255), T * .05f) { LineJoin = LineJoin.Round }) g.DrawLines(n, a); using (var n = new Pen(Color.FromArgb(22, 112, 245), T * .023f) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round }) g.DrawLines(n, a); } }
    // engine, hours, text
    float cx = t.X + T / 2, nf = T * .155f, iw = T * .165f, tw = Wide(g, e.No > 9 ? "88" : "8", nf, true), all = iw + T * .035f + tw, hy = t.Y + T * .135f; Icon(g, cx - all / 2 + iw / 2 + T * .006f, hy + T * .01f, iw, Color.FromArgb(150, 0, 10, 40), 3.1f); Icon(g, cx - all / 2 + iw / 2, hy, iw, Color.White, 2.4f); Text(g, e.No.ToString(), nf, true, Color.White, cx + all / 2 - tw / 2, hy, .5f, true);
    string s1 = k.Count == 0 ? "-" : N(Math.Abs(k[0].Left.Value)), like = new string('8', Math.Max(3, s1.Length)); float mid0 = t.Y + T * .225f, bar = dim ? T * .075f : 0, y2 = y1 - bar * 1.1f, word = red ? T * .115f : 0, mid = (mid0 + y2 - word) / 2, px = Math.Min((y2 - word - mid0) * (dim ? 1.18f : red ? 1.12f : 1.02f), T * .34f); while (Wide(g, like, px, true) + T * .015f + Wide(g, "h", px * .42f, true) > T * .86f) px *= .97f;
    float w1 = Wide(g, s1, px, true) + T * .015f + Wide(g, "h", px * .42f, true); var ink = !dim ? Color.White : red ? Color.FromArgb(255, 120, 108) : lv == 1 ? Amber : Color.FromArgb(112, 240, 170); w1 = Wide(g, s1, px, true) + T * .015f + Wide(g, "h", px * .42f, true); Text(g, s1, px, true, ink, cx - w1 / 2, mid, 0, true); if (k.Count > 0) Text(g, "h", px * .42f, true, ink, cx + w1 / 2, mid + px * .2f, 1, true); if (red) Text(g, "overdue", T * .098f, true, Color.White, cx, y2 - T * .066f, .5f, true);
    if (dim) { // level gauge; after a click it runs up from zero and a soft light passes along it
      var tube = new RectangleF(t.X + T * .09f, y1 - bar * .72f, T * .82f, bar); using (var p = Round(tube, bar)) { using (var b = new SolidBrush(Color.FromArgb(150, 0, 6, 20))) g.FillPath(b, p); using (var n = new Pen(Color.FromArgb(90, 255, 255, 255), Math.Max(1, T * .005f))) g.DrawPath(n, p); }
      float run = wave > 0 ? Math.Max(.02f, 1 - (float)Math.Pow(1 - Math.Min(1, time / .9f), 3)) : 1, len = Math.Max(bar * .8f, (tube.Width - T * .012f) * (float)part * run); var fill = new RectangleF(tube.X + T * .006f, tube.Y + T * .006f, len, bar - T * .012f);
      if (k.Count > 0) using (var p = Round(fill, fill.Height)) { using (var b = new LinearGradientBrush(new RectangleF(fill.X, fill.Y - 1, 10, fill.Height + 2), Mix(ink, Color.White, .35f), Mix(ink, Color.Black, .22f), 90f)) g.FillPath(b, p);
        if (wave > 0) { var old = g.Clip; g.SetClip(p, CombineMode.Intersect); float lx2 = tube.X + tube.Width * (float)((time * .42) % 1.3 - .15); Halo(g, lx2, fill.Y + fill.Height / 2, bar * 1.6f, Color.White, 170, 120, 50, 0); g.Clip = old; old.Dispose(); } } }
    var ln = Caption(e, bk); for (int i = 0; i < ln.Count && i < 3; i++) { float fz = fs; while (Wide(g, ln[i].S, fz, true) > T * .95f) fz *= .97f; Text(g, ln[i].S, fz, true, ln[i].C, cx, y1 + fs * (dim ? .42f : .3f) + (i + .5f) * fs * 1.36f, .5f); }
  }
  static List<PointF> Rim(RectangleF q, float rad) { // clockwise from the top middle
    var o = new List<PointF>(); Action<float, float, float, float> line = (ax, ay, bx, by) => { for (int i = 0; i < 12; i++) o.Add(new PointF(ax + (bx - ax) * i / 12f, ay + (by - ay) * i / 12f)); }; Action<float, float, int> arc = (ax, ay, a0) => { for (int i = 0; i < 8; i++) { double a = (a0 + i * 11.25) * Math.PI / 180; o.Add(new PointF(ax + rad * (float)Math.Cos(a), ay + rad * (float)Math.Sin(a))); } };
    float m = q.X + q.Width / 2; line(m, q.Y, q.Right - rad, q.Y); arc(q.Right - rad, q.Y + rad, -90); line(q.Right, q.Y + rad, q.Right, q.Bottom - rad); arc(q.Right - rad, q.Bottom - rad, 0); line(q.Right - rad, q.Bottom, q.X + rad, q.Bottom); arc(q.X + rad, q.Bottom - rad, 90); line(q.X, q.Bottom - rad, q.X, q.Y + rad); arc(q.X + rad, q.Y + rad, 180); line(q.X + rad, q.Y, m, q.Y); o.Add(new PointF(m, q.Y)); return o; }
  public class Line { public string S; public Color C; public bool B; }
  public static List<Line> Caption(Engine e, Book b) {
    var o = new List<Line>(); var k = e.Known; if (k.Count > 0) { var q = Reader.Group(e); o.Add(new Line { S = string.Join(" + ", q.Select(s => s.Interval.ToString()).ToArray()) + (q.Count == 1 ? " h service" : " h"), C = Color.White, B = true }); }
    int? u = Used(e, b); o.Add(new Line { S = "HX " + (u == null ? "no date" : u < 0 ? "check date" : u + (u == 1 ? " day" : " days")), C = Color.White, B = true });
    // Always three lines, so every plate is the same: what comes next, amber when it is already close (e.g. parts to order).
    if (k.Count > 0) { var q = Reader.Group(e); var x = k.FirstOrDefault(s => !q.Contains(s) && Reader.Level(s) > 0) ?? k.FirstOrDefault(s => !q.Contains(s)); if (x != null) o.Add(new Line { S = x.Interval + " h " + (x.Left < 0 ? "overdue" : "in " + Math.Max(1, Math.Round(x.Left.Value / 24)) + " d"), C = x.Left < 0 ? RedText : Reader.Level(x) > 0 ? Amber : Soft, B = true }); }
    else o.Insert(0, new Line { S = "no data", C = Amber, B = true });
    while (o.Count < 3) o.Add(new Line { S = "-", C = Soft, B = true });
    return o;
  }
  public static int? Used(Engine e, Book b) { return e.HxDate == null || b.Date == null ? (int?)null : (b.Date.Value - e.HxDate.Value).Days; }
  public static bool Over(Engine e) { return e.Known.Count > 0 && e.Known[0].Left < 0; }
  public static void Pill(Graphics g, RectangleF r, float q, int alpha) { using (var p = Round(r, q)) { using (var b = new SolidBrush(Color.FromArgb(alpha, 17, 30, 56))) g.FillPath(b, p); using (var n = new Pen(Color.FromArgb(82, 255, 255, 255), 1.2f)) g.DrawPath(n, p); } }
}
/// Works out where every ball goes and draws the whole set.
class Scene {
  public class Spot { public Engine E; public float X, Y, D, F; public RectangleF Cap; public List<Art.Line> Lines; public bool Hit(Point p) { double a = p.X - X, b = p.Y - Y; return D > 0 && a * a + b * b <= D * D / 4 || Cap.Contains(p); } }
  public List<Spot> Spots = new List<Spot>(); public Size Size; string note; float d, fs; readonly bool square, dark; readonly Book book; RectangleF noteBox; List<string> noteLines = new List<string>();
  public bool Pulse { get { return Spots.Any(s => Art.Over(s.E)); } }
  public Scene(Book b, string note, string layout, float dia, float cap, Size room, string style = "color") {
    square = style != "ball"; dark = style == "dark"; book = b;
    for (int i = 0; i < 6; i++) { Make(b, note, layout, dia, cap); float f = Math.Min(room.Width / (float)Size.Width, room.Height / (float)Size.Height); if (f >= 1) break; dia *= f * .985f; cap *= f * .985f; }
  }
  void Make(Book b, string nt, string layout, float dia, float cap) {
    d = dia; note = nt; fs = cap; Spots.Clear(); noteLines.Clear(); var en = b == null ? new List<Engine>() : b.Engines; int cols = layout == "column" ? 1 : layout == "block" ? 3 : Math.Max(1, en.Count); float m = d * .24f, y = m, W = 0;
    using (var bm = new Bitmap(1, 1)) using (var g = Graphics.FromImage(bm)) {
      if (square) { Squares(en, cols, ref y, ref W); goto notes; }
      // One grid: every column is as wide as the widest needs, every plate has the same size.
      float text = en.Count == 0 ? 0 : en.SelectMany(e => Art.Caption(e, b)).Max(q => Art.Wide(g, q.S, fs, q.B)), one = Math.Max(en.Any(Art.Over) ? d * 1.72f : d * 1.27f, text + fs * 1.9f); var cw = Enumerable.Repeat(one, cols).ToArray(); if (en.Count == 0) cw = new[] { fs * 28 }; W = cw.Sum() + m;
      for (int r = 0; r * cols < en.Count; r++) {
        var row = en.Skip(r * cols).Take(cols).ToList(); bool big = row.Any(Art.Over); float h = big ? d * 1.5f : d, x = m / 2, low = 0; if (big) y += d * .1f;
        for (int c = 0; c < row.Count; c++) {
          float dd = Art.Over(row[c]) ? d * 1.5f : d, cx = x + cw[c] / 2; var ln = Art.Caption(row[c], b); float w = text + fs * 1.2f, ph = 3 * fs * 1.36f + fs * .5f;
          Spots.Add(new Spot { E = row[c], X = cx, Y = y + h - dd / 2, D = dd, Lines = ln, Cap = new RectangleF(cx - w / 2, y + h + d * .14f, w, ph) }); low = Math.Max(low, Spots[Spots.Count - 1].Cap.Bottom); x += cw[c];
        }
        y = low + d * .14f;
      }
      notes: if (note != null) { float w = 0, max = Math.Min(W - m, fs * 48); string cur = ""; foreach (var q in note.Split(' ')) { if (cur != "" && Art.Wide(g, cur + " " + q, fs, true) > max - fs * 1.4f) { noteLines.Add(cur); cur = q; } else cur = cur == "" ? q : cur + " " + q; } noteLines.Add(cur);
        foreach (var q in noteLines) w = Math.Max(w, Art.Wide(g, q, fs, true)); noteBox = new RectangleF(W / 2 - w / 2 - fs * .7f, y, w + fs * 1.4f, noteLines.Count * fs * 1.36f + fs * .7f); y = noteBox.Bottom + d * .06f; }
      Size = new Size((int)Math.Ceiling(W), (int)Math.Ceiling(y));
    }
  }
  void Squares(List<Engine> en, int cols, ref float y, ref float W) {
    using (var bm = new Bitmap(1, 1)) using (var g = Graphics.FromImage(bm)) {
      float T = Math.Max(Art.TileText(g, en, book, fs) + fs * 1.5f, fs * 10.6f), gap = fs * 1.05f, pad = T * .1f; const float Big = 1.5f; if (en.Count == 0) { W = fs * 28; y = pad; return; }
      var cw = Enumerable.Range(0, cols).Select(c => en.Where((e, i) => i % cols == c).Any(Art.Over) ? T * Big + T * .1f : T).ToArray(); W = cw.Sum() + gap * (cols - 1) + pad * 2; if (en.Any(Art.Over)) { W += T * .14f; } y = pad;
      for (int r = 0; r * cols < en.Count; r++) { var row = en.Skip(r * cols).Take(cols).ToList(); bool big = row.Any(Art.Over); float h = big ? T * Big : T, x = (W - cw.Sum() - gap * (cols - 1)) / 2; if (big) y += T * .08f;
        for (int c = 0; c < row.Count; c++) { float t = Art.Over(row[c]) ? T * Big : T; var q = new RectangleF(x + (cw[c] - t) / 2, y + h - t, t, t); Spots.Add(new Spot { E = row[c], X = q.X + t / 2, Y = q.Y + t / 2, D = t, Cap = q, F = t / T * fs }); x += cw[c] + gap; }
        y += h + (big ? T * .2f : T * .12f); }
    }
  }
  public bool OnNote(Point p) { return note != null && noteBox.Contains(p); }
  /// The chosen ball on top of the rest: grow 0..1, seconds since the click.
  public Bitmap Chosen(Bitmap rest, Spot s, float grow, float t) {
    var bmp = new Bitmap(Size.Width, Size.Height, PixelFormat.Format32bppPArgb); float e = grow * grow * (3 - 2 * grow), calm = .016f + .05f * (float)Math.Exp(-t * 1.1);
    using (var g = Graphics.FromImage(bmp)) { Art.Setup(g); g.Clear(Color.Transparent); g.DrawImage(rest, new Rectangle(0, 0, rest.Width, rest.Height), 0, 0, rest.Width, rest.Height, GraphicsUnit.Pixel); float sweep = Math.Min(e, Math.Max(0.001f, 1 - (float)Math.Pow(1 - Math.Min(1, t / .75), 3))), gl = .65f + .35f * (float)Math.Sin(t * 2.6); if (square) { float q = 1 + .05f * e; Art.Tile(g, s.E, book, new RectangleF(s.X - s.D * q / 2, s.Y - s.D * q / 2, s.D * q, s.D * q), s.F * q, gl, dark, Math.Max(.001f, calm * e), t, sweep); } else Art.Ball(g, s.E, s.X, s.Y, s.D * (1 + .12f * e), .65f + .35f * (float)Math.Sin(t * 2.6), Math.Max(.001f, calm * e), t, Math.Min(e, Math.Max(0.001f, 1 - (float)Math.Pow(1 - Math.Min(1, t / .75), 3)))); } return bmp;
  }
  public Bitmap Render(float glow, Spot skip = null) {
    var bmp = new Bitmap(Size.Width, Size.Height, PixelFormat.Format32bppPArgb);
    using (var g = Graphics.FromImage(bmp)) { Art.Setup(g); g.Clear(Color.Transparent);
      foreach (var s in Spots.OrderBy(s => s.D)) { if (square) { if (s != skip) Art.Tile(g, s.E, book, s.Cap, s.F, glow, dark); continue; } if (s != skip) Art.Ball(g, s.E, s.X, s.Y, s.D, glow); Art.Pill(g, s.Cap, fs * 1.5f, 186); for (int i = 0; i < s.Lines.Count; i++) { var l = s.Lines[i]; float px = fs, w; while ((w = Art.Wide(g, l.S, px, l.B)) > s.Cap.Width - fs * .9f) px *= .96f; Art.Text(g, l.S, px, l.B, l.C, s.X, s.Cap.Y + fs * .25f + (i + .5f) * fs * 1.36f, .5f); } }
      if (note != null) { Art.Pill(g, noteBox, fs * 1.5f, 235); for (int i = 0; i < noteLines.Count; i++) Art.Text(g, noteLines[i], fs, true, Art.Amber, noteBox.X + noteBox.Width / 2, noteBox.Y + fs * .35f + (i + .5f) * fs * 1.36f, .5f); }
    } return bmp;
  }
  /// Top-left corner for a set whose top centre sits at fractions fx, fy of the work area.
  public static Point Place(Rectangle a, Size z, double fx, double fy) { int x = (int)(a.Left + a.Width * fx - z.Width / 2.0), y = (int)(a.Top + a.Height * fy); return new Point(Math.Max(a.Left, Math.Min(x, a.Right - z.Width)), Math.Max(a.Top, Math.Min(y, a.Bottom - z.Height))); }
}
/// Everything the workbook says about one engine.
class CardView {
  public readonly Engine E; readonly Book B; readonly float K; public bool Older; public int Show, Hover; public RectangleF Close, More, Back; public readonly List<KeyValuePair<RectangleF, int>> Rows = new List<KeyValuePair<RectangleF, int>>(); public float Full; public const float W = 760;
  public CardView(Engine e, Book b, float k) { E = e; B = b; K = k; }
  static string Hrs(double? v) { return v == null ? "-" : Art.N(v.Value); }
  float Para(Graphics g, string s, float px, Color c, float x, float y, float w) {
    string cur = ""; Action flush = () => { Art.Text(g, cur, px, false, c, x, y + px * .7f); y += px * 1.36f; };
    foreach (var q in s.Split(' ')) { if (cur != "" && Art.Wide(g, cur + " " + q, px, false) > w) { flush(); cur = q; } else cur = cur == "" ? q : cur + " " + q; } if (cur != "") flush(); return y;
  }
  const float HeadH = 74; void Head(Graphics g) { float y = 22, x = 28, R = W - 28; Back = RectangleF.Empty;
    if (Show > 0) { Back = new RectangleF(x - 6, y - 2, 44, 44); using (var b = new SolidBrush(Color.FromArgb(46, 255, 255, 255))) g.FillEllipse(b, Back); using (var n = new Pen(Color.White, 3) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round }) g.DrawLines(n, new[] { new PointF(Back.X + 26, Back.Y + 12), new PointF(Back.X + 16, Back.Y + 22), new PointF(Back.X + 26, Back.Y + 32) });
      Art.Text(g, Show + " h service", 32, true, Color.White, x + 52, y + 19); Art.Text(g, "Engine " + E.No, 25, true, Color.FromArgb(142, 208, 255), R - 62, y + 20, 1); }
    else { Art.Icon(g, x + 19, y + 20, 40, Color.White); Art.Text(g, "Engine " + E.No, 32, true, Color.White, x + 50, y + 19); Art.Text(g, Hrs(E.Hours) + " h", 32, true, Color.White, R - 62, y + 19, 1); }
    Close = new RectangleF(R - 40, y - 2, 44, 44); using (var b = new SolidBrush(Color.FromArgb(46, 255, 255, 255))) g.FillEllipse(b, Close); using (var n = new Pen(Color.White, 3) { StartCap = LineCap.Round, EndCap = LineCap.Round }) { float cx = Close.X + 22, cy = Close.Y + 22; g.DrawLine(n, cx - 8, cy - 8, cx + 8, cy + 8); g.DrawLine(n, cx + 8, cy - 8, cx - 8, cy + 8); }
  }
  void Paint(Graphics g) {
    float y = 74, x = 28, R = W - 28; const float F = 21; Rows.Clear(); if (Show > 0) { Jobs(g); return; }
    Art.Text(g, B.Date == null ? "No date in the file" : "Data from " + B.Date.Value.ToString("d MMM yyyy", Art.En), F, false, Art.Soft, x, y + 8); y += 36;
    float[] c = { x, 300, 432, 580, R }; string[] h = { "Service", "Done at", "Due at", "Hours left", "Days left" }; for (int i = 0; i < 5; i++) Art.Text(g, h[i], F - 2, false, Art.Soft, c[i], y + 10, i == 0 ? 0 : 1); y += 28;
    using (var n = new Pen(Color.FromArgb(56, 255, 255, 255), 1.2f)) {
      foreach (var s in E.Services) { var hit = new RectangleF(x - 14, y, W - 28, 38); Rows.Add(new KeyValuePair<RectangleF, int>(hit, s.Interval)); if (Hover == s.Interval) using (var p = Art.Round(RectangleF.Inflate(hit, 0, -2), 16)) using (var b = new SolidBrush(Color.FromArgb(70, 70, 150, 255))) g.FillPath(b, p); g.DrawLine(n, x, y, R, y); int lv = s.Left == null ? 0 : Reader.Level(s); var col = lv == 2 ? Art.RedText : lv == 1 ? Art.Amber : Art.Green;
        Art.Text(g, s.Interval + " h", F, true, Color.White, c[0], y + 19); float ax = c[0] + 106; using (var q = new Pen(Color.FromArgb(142, 208, 255), 2.4f) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round }) g.DrawLines(q, new[] { new PointF(ax, y + 13), new PointF(ax + 6, y + 19), new PointF(ax, y + 25) }); Art.Text(g, Hrs(s.Done), F, false, Color.White, c[1], y + 19, 1); Art.Text(g, s.Done == null ? "-" : Art.N(s.Due), F, false, Color.White, c[2], y + 19, 1);
        Art.Text(g, s.Left == null ? "no data" : s.Left < 0 ? Art.N(-s.Left.Value) + " over" : Art.N(s.Left.Value), F + 1, true, col, c[3], y + 19, 1); Art.Text(g, s.Left == null ? "-" : s.Left < 0 ? "overdue" : (s.Left.Value / 24).ToString(s.Left < 240 ? "0.0" : "0", Art.En), F, false, col, c[4], y + 19, 1); y += 38; }
      g.DrawLine(n, x, y, R, y); y += 8; Art.Text(g, "Click a service to see its jobs. Days are counted at 24 running hours a day", F - 4, false, Art.Soft, x, y + 11); y += 40;
      int? u = Art.Used(E, B); Art.Text(g, "Heat exchanger", F + 2, true, Color.White, x, y + 10); Art.Text(g, u == null ? "no date in the file" : u < 0 ? "check the date in the file" : u + " days in use, changed " + E.HxDate.Value.ToString("d MMM yyyy", Art.En), F, false, Color.White, R, y + 10, 1); y += 42;
      Art.Text(g, "Work carried out this month", F + 2, true, Color.White, x, y + 10); y += 32; if (E.Works.Count == 0) { Art.Text(g, "No services recorded this month", F, false, Art.Soft, x, y + 12); y += 32; }
      foreach (var w in E.Works) { g.DrawLine(n, x, y, R, y); y += 8; Art.Text(g, w.When, F, true, Color.White, x, y + 13); Art.Text(g, w.Service == "" ? "" : w.Service + " h service", F, true, Color.White, 200, y + 13); Art.Text(g, w.Hours == "" ? "" : "at " + Num(w.Hours) + " h", F, false, Color.White, R, y + 13, 1); y = Para(g, w.Text, F - 1, Color.FromArgb(222, 231, 244), x, y + 28, R - x) + 8; }
      More = RectangleF.Empty; y += 6; int cnt = E.Older.Count; if (cnt == 0) { Art.Text(g, "No earlier work found in the last 12 months", F - 2, false, Art.Soft, x, y + 12); y += 32; }
      else { string t = Older ? "Hide last 12 months" : "Last 12 months (" + cnt + ")"; More = new RectangleF(x, y, Art.Wide(g, t, F, true) + 44, 44); using (var p = Art.Round(More, 44)) using (var b = new SolidBrush(Color.FromArgb(46, 255, 255, 255))) g.FillPath(b, p); Art.Text(g, t, F, true, Color.White, More.X + 22, More.Y + 22); y += 56;
        if (Older) foreach (var w in E.Older) { g.DrawLine(n, x, y, R, y); y += 8; Art.Text(g, w.When, F, true, Color.White, x, y + 13); Art.Text(g, w.Service == "" ? "" : w.Service + " h service", F, true, Color.White, 200, y + 13); Art.Text(g, w.Hours == "" ? "" : "at " + Num(w.Hours) + " h", F, false, Color.White, R, y + 13, 1); y = Para(g, w.Text, F - 1, Color.FromArgb(222, 231, 244), x, y + 28, R - x) + 8; } }
    }
    Full = y + 14;
  }
  /// The jobs of one service only, in place of the table.
  void Jobs(Graphics g) {
    float y = 80, x = 28, R = W - 28; const float F = 21; var s = E.Services.FirstOrDefault(q => q.Interval == Show);
    if (s != null && s.Left != null) { int lv = Reader.Level(s); Art.Text(g, (s.Left < 0 ? "Overdue by " + Art.N(-s.Left.Value) + " h" : Art.N(s.Left.Value) + " h left") + ", due at " + Art.N(s.Due) + " h", F, true, lv == 2 ? Art.RedText : lv == 1 ? Art.Amber : Art.Green, x, y + 10); y += 40; }
    List<Job> list; if (!B.Jobs.TryGetValue(Show, out list) || list.Count == 0) { y = Para(g, "There is no job list for the " + Show + " h service. It can be added to the file ServiceJobs.txt next to the program.", F, Color.White, x, y + 4, R - x); Full = y + 22; return; }
    using (var n = new Pen(Color.FromArgb(56, 255, 255, 255), 1.2f)) foreach (var j in list) { g.DrawLine(n, x, y, R, y); Art.Text(g, j.No, F, true, Color.FromArgb(142, 208, 255), x + 26, y + 9 + F * .7f, 1); y = Para(g, j.Text, F, Color.White, x + 44, y + 9, R - x - 44) + 7; }
    if (B.JobsFromExcel) { y += 6; Art.Text(g, "From the sheet Service Schedule in the Excel file", F - 4, false, Art.Soft, x, y + 11); y += 24; } Full = y + 14;
  }
  static string Num(string s) { double v; return double.TryParse(s, NumberStyles.Float, Art.En, out v) ? Art.N(v) : s; }
  public Bitmap Render(int maxPx, ref float scroll) {
    using (var t = new Bitmap(1, 1)) using (var g = Graphics.FromImage(t)) { Art.Setup(g); Paint(g); }
    float vis = Math.Min(Full, maxPx / K); scroll = Math.Max(0, Math.Min(scroll, Full - vis)); var bmp = new Bitmap((int)(W * K), (int)(vis * K), PixelFormat.Format32bppPArgb);
    using (var g = Graphics.FromImage(bmp)) { Art.Setup(g); g.Clear(Color.Transparent); g.ScaleTransform(K, K); var box = new RectangleF(1, 1, W - 2, vis - 2); Art.Pill(g, box, 52, 240);
      using (var p = Art.Round(new RectangleF(3, 3, W - 6, 60), 48)) using (var b = new LinearGradientBrush(new RectangleF(0, 0, W, 66), Color.FromArgb(44, 255, 255, 255), Color.FromArgb(0, 255, 255, 255), 90f)) g.FillPath(b, p);
      Head(g); g.SetClip(new RectangleF(0, HeadH, W, vis - HeadH - 4)); g.TranslateTransform(0, -scroll); Paint(g); g.TranslateTransform(0, scroll);
      if (Full > vis + 1) { float th = vis - HeadH - 24, bh = th * (vis - HeadH) / (Full - HeadH), by = HeadH + (th - bh) * scroll / (Full - vis); using (var p = Art.Round(new RectangleF(W - 14, by, 7, bh), 7)) using (var b = new SolidBrush(Color.FromArgb(130, 255, 255, 255))) g.FillPath(b, p); }
    } return bmp;
  }
}
