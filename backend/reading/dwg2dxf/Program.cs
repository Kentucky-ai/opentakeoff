// Ported from Kentucky AI research opentakeoff/sidecar/dwg2dxf/Program.cs @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// A DWG drawing as DXF, for sidecar/cad_to_pdf.py (goal VECTOR_READER.md R3): ACadSharp (MIT) reads the DWG
// (AutoCAD R14 to 2018+, AC1014-AC1032) and writes it back as ASCII DXF of the same version. Objects ACadSharp does
// not know (AEC/MEP proxies, RTEXT) are kept as unknown and left out of the DXF; drawn ones are counted
// (unknown_entities) apart from the notes on styles and other objects that draw nothing.
//
// A TABLE is written as what it draws: a reference to its own block (*T…), where the table stands; ACadSharp's DXF
// writer leaves the table entity out, and its words with it (VA SD237300-01's schedule).
//
// Usage: Dwg2Dxf IN.dwg OUT.dxf   Prints one JSON line; exit 0 on success, 1 on failure.
using ACadSharp;
using ACadSharp.Entities;
using ACadSharp.IO;
using ACadSharp.Tables;

const string EngineVersion = "otp-dwg2dxf/1 ACadSharp/3.8.0";
if (args.Length == 1 && args[0] == "--version")
{
    Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(new { ok = true, engine = EngineVersion }));
    return 0;
}
// Fictional fixture built with the same permissive library; exercises actual DWG decoding.
if (args.Length == 2 && args[0] == "--fixture")
{
    var fixture = new CadDocument();
    fixture.Header.Version = ACadSharp.ACadVersion.AC1027;
    fixture.Entities.Add(new Line { StartPoint = new CSMath.XYZ(0,0,0), EndPoint = new CSMath.XYZ(100,0,0) });
    fixture.Entities.Add(new TextEntity { Value = "ROOM 101", Height = 5, InsertPoint = new CSMath.XYZ(10,10,0) });
    using var writer = new DwgWriter(args[1], fixture);
    writer.Write();
    Console.WriteLine("{\"ok\":true}");
    return 0;
}
if (args.Length != 2)
{
    Console.WriteLine("{\"ok\":false,\"error\":\"expected input DWG and output DXF\"}");
    return 1;
}
int notes = 0, unknownEntities = 0;
void Note(object? sender, NotificationEventArgs e)
{
    notes++;
    if (e.Message.Contains("UnknownEntity")) unknownEntities++;   // a drawn object of a type ACadSharp cannot interpret
}
try
{
    CadDocument doc = DwgReader.Read(args[0], Note);
    int tables = 0;
    foreach (BlockRecord owner in doc.BlockRecords.ToList())
    {
        foreach (TableEntity table in owner.Entities.OfType<TableEntity>().ToList())
        {
            if (table.Block == null) continue;
            var drawn = new Insert(table.Block)
            {
                InsertPoint = table.InsertPoint, Rotation = table.Rotation, Normal = table.Normal,
                XScale = table.XScale, YScale = table.YScale, ZScale = table.ZScale,
                Layer = table.Layer, Color = table.Color,
            };
            owner.Entities.Remove(table);
            owner.Entities.Add(drawn);
            tables++;
        }
    }
    using (var w = new DxfWriter(args[1], doc, false))
    {
        w.OnNotification += Note;
        w.Write();
    }
    Console.WriteLine($"{{\"ok\":true,\"version\":\"{doc.Header.Version}\",\"entities\":{doc.Entities.Count()},\"unknown_entities\":{unknownEntities},\"tables\":{tables},\"notifications\":{notes}}}");
    return 0;
}
catch (Exception ex)
{
    Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(new {
        ok = false, error = $"DWG reader failed ({ex.GetType().Name}); export it from AutoCAD as DXF or PDF"
    }));
    return 1;
}
