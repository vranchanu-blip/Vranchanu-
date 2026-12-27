using System; using System.Collections.Generic; using System.Drawing; using System.IO; using System.Linq; using System.Reflection; using System.Threading; using System.Windows.Forms; using Microsoft.Win32;
class Card : Glass {
  CardView v; float k, scroll; Rectangle area; Point want; readonly System.Windows.Forms.Timer idle = new System.Windows.Forms.Timer { Interval = 60000 };
  public int No { get { return v == null || !Visible ? 0 : v.E.No; } }
  IntPtr front; public Card() : base(true) { Text = "Engine details"; idle.Tick += (s, e) => Shut(); }
  public void Shut() { idle.Stop(); if (Visible) Hide(); }
  /// at: point under the ball (top centre of the card), or beside it for the column.
  public void Open(Engine e, Book b, float scale, Rectangle a, Point at, int side) {
    bool same = v != null && v.E.No == e.No && Visible; var n = new CardView(e, b, scale); if (same) { n.Older = v.Older; n.Show = v.Show; } else scroll = 0; v = n; k = scale; area = a; want = at; this.side = side; Redo(); if (!same) { front = Win.Real ? Win.GetForegroundWindow() : IntPtr.Zero; if (!Visible) Show(); OnTop(); idle.Stop(); idle.Start(); }
  }
  int side;
  void Redo() {
    int room = side == 0 ? Math.Max(area.Bottom - want.Y - 8, (int)(area.Height * .72)) : area.Height - 16; var bmp = v.Render(room, ref scroll); int w = bmp.Width, h = bmp.Height, x = side == 0 ? want.X - w / 2 : side < 0 ? want.X - w : want.X, y = side == 0 ? want.Y : want.Y - h / 2;
    Show(new List<Bitmap> { bmp }, new Point(Math.Max(area.Left + 8, Math.Min(x, area.Right - w - 8)), Math.Max(area.Top + 4, Math.Min(y, area.Bottom - h - 4))));
  }
  /// Gets out of the way as soon as another program comes to the front.
  public void Check(IntPtr mine) { if (!Win.Real || !Visible) return; var f = Win.GetForegroundWindow(); if (f == front || f == Handle || f == mine || Win.IsDesk(f)) return; Shut(); }
  void Touch() { idle.Stop(); idle.Interval = v != null && v.Show > 0 ? 600000 : 60000; idle.Start(); }
  int RowAt(Point p) { if (v == null || v.Show > 0 || p.Y / k <= 74) return 0; var q = In(p); return v.Rows.Where(r => r.Key.Contains(q)).Select(r => r.Value).FirstOrDefault(); }
  bool OnBack(Point p) { return v.Show > 0 && v.Back.Contains(new PointF(p.X / k, p.Y / k)); }
  float was; void Page(int hours) { if (hours > 0) was = scroll; v.Show = hours; v.Hover = 0; scroll = hours > 0 ? 0 : was; Redo(); Touch(); }
  protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); if (v != null && v.Hover != 0 && Visible) { v.Hover = 0; Redo(); } }
  PointF In(Point p) { return new PointF(p.X / k, p.Y / k + scroll); }
  protected override void OnMouseMove(MouseEventArgs e) { Touch(); if (v == null) return; int h = RowAt(e.Location); if (h != v.Hover) { v.Hover = h; Redo(); } Cursor = h > 0 || OnBack(e.Location) || OnX(e.Location) || OnMore(e.Location) ? Cursors.Hand : Cursors.Default; }
  protected override void OnMouseWheel(MouseEventArgs e) { Touch(); if (v == null) return; float o = scroll; scroll -= e.Delta * .6f; float s = Math.Max(0, Math.Min(scroll, v.Full - Height / k)); if (Math.Abs(s - o) > .5f) Redo(); else scroll = s; }
  protected override void OnMouseUp(MouseEventArgs e) { Touch(); if (e.Button != MouseButtons.Left || v == null) return; if (OnX(e.Location)) Shut(); else if (OnBack(e.Location)) Page(0); else if (RowAt(e.Location) > 0) Page(RowAt(e.Location)); else if (OnMore(e.Location)) { float at = v.More.Y; v.Older = !v.Older; if (v.Older) scroll = at - 90; Redo(); } }
  bool OnX(Point p) { return v.Close.Contains(new PointF(p.X / k, p.Y / k)); } bool OnMore(Point p) { return v.Show == 0 && p.Y / k > 74 && v.More.Contains(In(p)); }
}
class Main_ : Glass {
  Book book; string err, warn; bool loading, modal; Scene scene; readonly float S; readonly Card card = new Card(); readonly NotifyIcon tray; readonly ContextMenuStrip menu = new ContextMenuStrip(); Point? grab; Point origin; bool moved; int step; string shown = "";
  readonly System.Windows.Forms.Timer pulse = new System.Windows.Forms.Timer { Interval = 90 };
  static bool Above { get { return Cfg.Get("above") == "1"; } }
  void Level_() { try { if (Above) { OnTop(); card.OnTop(); } else if (Visible) { card.Check(Handle); Win.OnDesktop(Handle); } } catch { } }
  Main_() : base(false) {
    Text = "Engine Hours Widget"; using (var g = Graphics.FromHwnd(IntPtr.Zero)) S = g.DpiX / 96f; Icon = new Icon(Assembly.GetExecutingAssembly().GetManifestResourceStream("app.ico"));
    menu.Font = new Font("Segoe UI", 16 * S, GraphicsUnit.Pixel);
    menu.Items.Add("Refresh now", null, (s, e) => LoadData()); menu.Items.Add("Settings...", null, (s, e) => OpenSettings()); menu.Items.Add("Hide / show", null, (s, e) => { card.Shut(); Visible = !Visible; if (Visible) Layout_(); }); menu.Items.Add(new ToolStripSeparator()); menu.Items.Add("Exit", null, (s, e) => Close());
    tray = new NotifyIcon { Icon = Icon, Text = "Engine Hours", ContextMenuStrip = menu, Visible = true }; tray.DoubleClick += (s, e) => { Visible = true; Layout_(); };
    var poll = new System.Windows.Forms.Timer { Interval = Cfg.Int("pollsec", 60) * 1000 }; poll.Tick += (s, e) => LoadData(); poll.Start();
    var top = new System.Windows.Forms.Timer { Interval = 400 }; top.Tick += (s, e) => { if (!modal && !menu.Visible && grab == null) Level_(); }; top.Start();
    anim.Tick += (s, e) => { try { Animate(); } catch (Exception x) { Cfg.Log(x); anim.Stop(); pick = 0; Drop(); try { Live(null); } catch { } } }; pulse.Tick += (s, e) => { int n = Frames; if (n < 2 || !Visible) return; step = (step + 1) % (2 * n - 2); Frame(step < n ? step : 2 * n - 2 - step); if (step == n - 1 && --beats <= 0) pulse.Stop(); };
    EventHandler disp = (s, e) => { try { BeginInvoke((Action)(() => { card.Shut(); Layout_(); })); } catch { } }; SystemEvents.DisplaySettingsChanged += disp; Load += (s, e) => Layout_();
    Shown += (s, e) => { FixRun(); LoadData(); if (Cfg.Get("path") == "") OpenSettings(); }; FormClosed += (s, e) => { SystemEvents.DisplaySettingsChanged -= disp; tray.Visible = false; tray.Dispose(); };
  }
  // --- click animation
  readonly System.Windows.Forms.Timer anim = new System.Windows.Forms.Timer { Interval = 15 }; readonly System.Diagnostics.Stopwatch clock = new System.Diagnostics.Stopwatch(); Bitmap rest; int pick; float grow; double last; bool still;
  void Choose(int no) { pick = no; grow = 0; last = 0; still = false; Drop(); clock.Reset(); clock.Start(); pulse.Stop(); anim.Start(); }
  // The red light beats three times when a service has just become overdue (or at start), then stays on.
  int beats; HashSet<int> late = new HashSet<int>();
  void Glow() { int n = Frames; if (n < 2) { pulse.Stop(); return; } if (beats > 0) pulse.Start(); else { pulse.Stop(); step = n - 1; Frame(step); } }
  void Drop() { if (rest != null) { rest.Dispose(); rest = null; } }
  void Animate() {
    var s = scene == null || pick == 0 ? null : scene.Spots.FirstOrDefault(q => q.E.No == pick); double now = clock.Elapsed.TotalSeconds; float dt = (float)Math.Min(.1, now - last); last = now; bool on = card.No == pick;
    if (on && still && rest != null) return; // at rest: nothing to redraw until the card closes
    // Moves fast first, then settles (about 0.2 s), and turns back from where it is.
    float goal = on ? 1 : 0; grow += (goal - grow) * (1 - (float)Math.Exp(-dt / (on ? .055f : .042f))); if (Math.Abs(goal - grow) < .012f) grow = goal; still = on && grow >= 1 && Scene.Settled((float)now); if (s == null || !Visible || (!on && grow <= 0)) { anim.Stop(); pick = 0; Drop(); Live(null); Glow(); return; }
    if (rest == null) rest = scene.Render(1, s); Live(scene.Chosen(rest, s, grow, (float)now));
  }
  /// The chosen monitor; the right-hand one the first time; the main one while the chosen is switched off.
  Screen Mon() { string n = Cfg.Get("screen"); return Screen.AllScreens.FirstOrDefault(s => s.DeviceName == n) ?? (n == "" ? Screen.AllScreens.OrderByDescending(s => s.Bounds.Left).First() : Screen.PrimaryScreen); }
  float Dia() { string z = Cfg.Get("size", "medium"); return S * (z == "mini" ? 42 : z == "xs" ? 54 : z == "small" ? 66 : z == "medium" ? 82 : z == "xl" ? 224 : 160); }
  float Cap() { string z = Cfg.Get("size", "medium"); return S * (z == "mini" ? 11 : z == "xs" ? 11.5f : z == "small" ? 14 : z == "medium" ? 15.5f : z == "xl" ? 28 : 20.5f); }
  string Notice() {
    if (book == null) return Cfg.Get("path") == "" ? "Click here to choose the folder with your Excel files" : err ?? "Reading the files...";
    if (err != null) return err + ". Showing the last data read"; if (warn != null) return warn; if (book.Date == null) return "No date found in the file"; int a = (DateTime.Today - book.Date.Value).Days; return a > 2 ? "Data is " + a + " days old. Real hours left may be lower" : null;
  }
  void Layout_() {
    var a = Mon().WorkingArea; string ly = Cfg.Get("layout", "row"); Art.Rows = Cfg.Get("size") == "mini" ? 2 : 3; scene = new Scene(book, Notice(), ly, Dia(), Cap(), a.Size, Cfg.Get("style", "color"));
    var at = Scene.Place(a, scene.Size, Cfg.Dbl("fx", ly == "row" ? .5 : 1), Cfg.Dbl("fy", 0)); var fr = new List<Bitmap>(); if (scene.Pulse) for (int i = 0; i < 10; i++) fr.Add(scene.Render(i / 9f)); else fr.Add(scene.Render(1)); var now = new HashSet<int>(scene.Spots.Where(q => Art.Over(q.E)).Select(q => q.E.No)); if (now.Any(q => !late.Contains(q))) beats = 3; late = now; step = fr.Count - 1; Show(fr, at); Frame(step); Drop(); still = false; if (anim.Enabled) pulse.Stop(); else Glow();
    if (card.No > 0) { var s = scene.Spots.FirstOrDefault(q => q.E.No == card.No); if (s != null) OpenCard(s); }
  }
  void OpenCard(Scene.Spot s) {
    var a = Mon().WorkingArea; float k = S * (Cfg.Get("size") == "xl" ? 1.2f : 1f); bool col = Cfg.Get("layout", "row") == "column"; bool right = Left + s.X > a.Left + a.Width / 2;
    if (col) card.Open(s.E, book, k, a, new Point(right ? Left + (int)(s.X - s.D * .72f) : Left + (int)(s.X + s.D * .72f), Top + (int)s.Y), right ? -1 : 1); else card.Open(s.E, book, k, a, new Point(Left + (int)s.X, Top + (int)s.Cap.Bottom + (int)(8 * S)), 0);
  }
  void LoadData() {
    string path = Cfg.Get("path"); if (loading || path == "") return; loading = true;
    ThreadPool.QueueUserWorkItem(_ => { Book b = null; string w = null, er = null; try { b = Reader.Load(path, out w); try { Reader.JobFile(Path.Combine(Application.StartupPath, "ServiceJobs.txt"), b); } catch (Exception x) { Cfg.Log(x); } var quick = b; if (book == null) { quick = new Book { Jobs = b.Jobs, JobsFromExcel = b.JobsFromExcel, Date = b.Date, File = b.File, Engines = b.Engines.Select(q => new Engine { No = q.No, Hours = q.Hours, HxDate = q.HxDate, Services = q.Services, Works = q.Works }).ToList() }; string qw = w; BeginInvoke((Action)(() => { if (path == Cfg.Get("path") && book == null) { book = quick; warn = qw; err = null; Layout_(); } })); } Reader.History(path, b); } catch (Exception e) { er = e.Message; }
      try { BeginInvoke((Action)(() => { loading = false; if (path != Cfg.Get("path")) { LoadData(); return; } if (b != null) book = b; err = er; warn = w; string key = Key(); if (key != shown) { shown = key; Layout_(); } })); } catch { } });
  }
  string Key() { return Notice() + "|" + (book == null ? "" : string.Join("~", book.Jobs.Select(j => j.Key + ":" + string.Join("~", j.Value.Select(q => q.No + q.Text).ToArray())).ToArray()) + book.File + book.Date + string.Join(";", book.Engines.Select(e => e.No + ":" + e.Hours + ":" + e.HxDate + ":" + string.Join(",", e.Services.Select(s => s.Interval + "=" + s.Done).ToArray()) + string.Join(",", e.Works.Concat(e.Older).Select(w => w.When + w.Hours + w.Service + w.Text).ToArray())).ToArray())); }
  protected override void OnMouseDown(MouseEventArgs e) { if (e.Button == MouseButtons.Left) { grab = PointToScreen(e.Location); origin = Location; moved = false; } }
  protected override void OnMouseMove(MouseEventArgs e) {
    if (grab == null) { Cursor = scene != null && scene.Spots.Any(s => s.Hit(e.Location)) || book == null ? Cursors.Hand : Cursors.Default; return; }
    var p = Cursor.Position; int dx = p.X - grab.Value.X, dy = p.Y - grab.Value.Y; if (!moved && Math.Abs(dx) + Math.Abs(dy) < 6 * S) return; if (!moved) { card.Shut(); if (anim.Enabled) { grow = 0; Animate(); } } moved = true; Location = new Point(origin.X + dx, origin.Y + dy);
  }
  protected override void OnMouseUp(MouseEventArgs e) {
    if (e.Button == MouseButtons.Right) { if (Win.Real) Win.SetForegroundWindow(Handle); menu.Show(Cursor.Position); return; } if (e.Button != MouseButtons.Left || grab == null) return; grab = null;
    if (moved) { var sc = Screen.FromPoint(new Point(Left + Width / 2, Top + Height / 2)); var a = sc.WorkingArea; Cfg.Set("screen", sc.DeviceName); Cfg.Set("fx", (Left + Width / 2.0 - a.Left) / a.Width); Cfg.Set("fy", Math.Max(0, (Top - a.Top) / (double)a.Height)); Cfg.Save(); Layout_(); return; }
    if (scene == null) return; if (book == null) { OpenSettings(); return; } var s = scene.Spots.FirstOrDefault(q => q.Hit(e.Location)); if (s == null) { if (scene.OnNote(e.Location)) OpenSettings(); return; } if (card.No == s.E.No) card.Shut(); else { OpenCard(s); Choose(s.E.No); }
  }
  const string Run = @"Software\Microsoft\Windows\CurrentVersion\Run", Name_ = "EngineHoursWidget";
  static string RunNow() { try { using (var k = Registry.CurrentUser.OpenSubKey(Run)) return k == null ? null : k.GetValue(Name_) as string; } catch { return null; } }
  static bool SetRun(bool on) { try { using (var k = Registry.CurrentUser.CreateSubKey(Run)) if (on) k.SetValue(Name_, "\"" + Application.ExecutablePath + "\""); else k.DeleteValue(Name_, false); return true; } catch { return false; } }
  static void FixRun() { var r = RunNow(); if (r != null && r != "\"" + Application.ExecutablePath + "\"") SetRun(true); } // the program was moved
  void OpenSettings() {
    if (modal) return; modal = true; card.Shut(); Func<float, int> P = q => (int)Math.Round(q * S);
    using (var fn = new Font("Segoe UI", 18 * S, GraphicsUnit.Pixel)) using (var f = new Form { Text = "Engine Hours - Settings", FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false, TopMost = true, StartPosition = FormStartPosition.Manual, AutoScaleMode = AutoScaleMode.None, Font = fn, ClientSize = new Size(P(620), P(446)), Icon = Icon }) {
      var a = Mon().WorkingArea; f.Location = new Point(a.Left + (a.Width - f.Width) / 2, a.Top + (a.Height - f.Height) / 2);
      Func<Control, int, int, int, int, Control> add = (c, x, y, w, h) => { c.SetBounds(P(x), P(y), P(w), P(h)); f.Controls.Add(c); return c; };
      add(new Label { Text = "Main folder with the year folders (choose it only once)" }, 20, 18, 580, 28); var path = new TextBox { Text = Cfg.Get("path") }; add(path, 20, 48, 580, 32);
      var b1 = new Button { Text = "Choose folder..." }; add(b1, 20, 90, 180, 40);
      b1.Click += (s, e) => { using (var d = new FolderBrowserDialog { SelectedPath = Directory.Exists(path.Text) ? path.Text : "", Description = "Choose the main folder. Year and month folders inside it are found by themselves." }) if (d.ShowDialog(f) == DialogResult.OK) path.Text = d.SelectedPath; };
      string[] yk = { "color", "dark", "ball" }, sk = { "mini", "xs", "small", "medium", "large", "xl" }, lk = { "row", "column", "block" }; Func<string, string[], string[], string, int, ComboBox> pick = (t, keys, names, now, y) => { add(new Label { Text = t }, 20, y + 4, 160, 28); var c = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList }; c.Items.AddRange(names); c.SelectedIndex = Math.Max(0, Array.IndexOf(keys, now)); add(c, 210, y, 240, 32); return c; };
      var sty = pick("Style", yk, new[] { "Color squares", "Dark squares", "Balls" }, Cfg.Get("style", "color"), 248); var size = pick("Size", sk, new[] { "Mini", "Extra small", "Small", "Medium", "Large", "Extra large" }, Cfg.Get("size", "medium"), 156); var lay = pick("Layout", lk, new[] { "Row", "Column", "Block 3 x 2" }, Cfg.Get("layout", "row"), 202);
      bool on = RunNow() != null; var auto = new CheckBox { Text = "Start with Windows", Checked = on || Cfg.Get("saved") == "" }; add(auto, 20, 298, 400, 34); var abv = new CheckBox { Text = "Keep above other windows", Checked = Above }; add(abv, 20, 332, 400, 34);
      var ok = new Button { Text = "Save", DialogResult = DialogResult.OK }; add(ok, 350, 386, 120, 42); var no = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel }; add(no, 480, 386, 120, 42); f.AcceptButton = ok; f.CancelButton = no;
      if (f.ShowDialog() == DialogResult.OK) { string np = path.Text.Trim().Trim('"'); if (np != Cfg.Get("path")) { book = null; err = warn = null; } if (lk[lay.SelectedIndex] != Cfg.Get("layout", "row")) { Cfg.Set("fx", lay.SelectedIndex == 0 ? .5 : 1); Cfg.Set("fy", 0); }
        Cfg.Set("path", np); Cfg.Set("size", sk[size.SelectedIndex]); Cfg.Set("layout", lk[lay.SelectedIndex]); Cfg.Set("saved", 1); Cfg.Set("style", yk[sty.SelectedIndex]); Cfg.Set("above", abv.Checked ? 1 : 0); Cfg.Save(); if ((auto.Checked || on) && !SetRun(auto.Checked)) MessageBox.Show(f, "Windows did not allow changing the startup setting."); shown = ""; Layout_(); LoadData(); }
    } modal = false;
  }
  [STAThread] static void Main() { bool first; using (new Mutex(true, "EngineHoursWidget2", out first)) { if (!first) return; try { Win.SetProcessDPIAware(); } catch { } Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false); Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException); Application.ThreadException += (s, e) => Cfg.Log(e.Exception); Application.Run(new Main_()); } }
}
