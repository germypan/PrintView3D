using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using System.Drawing;
using System.Drawing.Imaging;

namespace PrintView3D.Thumbnail
{
    [ComVisible(true), Guid("B824B49D-22AC-4161-AC8A-9916E8FA3F7F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IInitializeWithStream
    {
        [PreserveSig] int Initialize(IStream stream, uint mode);
    }

    [ComVisible(true), Guid("E357FCCD-A995-4576-B01F-234630154E96"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IThumbnailProvider
    {
        [PreserveSig] int GetThumbnail(uint edge, out IntPtr bitmap, out WtsAlphaType alphaType);
    }

    public enum WtsAlphaType : int { Unknown = 0, Rgb = 1, Argb = 2 }

    [ComVisible(true), Guid("7D1B70A5-8FE9-4A2D-AED7-FD4038A433D1"),
     ProgId("PrintView3D.ThumbnailProvider"), ClassInterface(ClassInterfaceType.None)]
    public sealed class ThumbnailProvider : IInitializeWithStream, IThumbnailProvider
    {
        private byte[] content;
        private const int MaxFileBytes = 512 * 1024 * 1024;

        public int Initialize(IStream stream, uint mode)
        {
            try
            {
                if (stream == null) return unchecked((int)0x80070057);
                stream.Seek(0, 0, IntPtr.Zero);
                var buffer = new byte[64 * 1024];
                using (var output = new MemoryStream())
                {
                    while (true)
                    {
                        var readPtr = Marshal.AllocHGlobal(sizeof(int));
                        int read;
                        try
                        {
                            stream.Read(buffer, buffer.Length, readPtr);
                            read = Marshal.ReadInt32(readPtr);
                        }
                        finally { Marshal.FreeHGlobal(readPtr); }
                        if (read <= 0) break;
                        if (output.Length + read > MaxFileBytes) return unchecked((int)0x800700DF);
                        output.Write(buffer, 0, read);
                    }
                    content = output.ToArray();
                }
                return 0;
            }
            catch (Exception ex) { return Marshal.GetHRForException(ex); }
        }

        public int GetThumbnail(uint edge, out IntPtr bitmap, out WtsAlphaType alphaType)
        {
            bitmap = IntPtr.Zero;
            alphaType = WtsAlphaType.Argb;
            try
            {
                if (content == null || content.Length == 0) return unchecked((int)0x80004005);
                var triangles = ModelReader.Read(content);
                if (triangles.Count == 0) return unchecked((int)0x80004005);
                bitmap = Rasterizer.Render(triangles, (int)Math.Max(32u, Math.Min(edge, 256u)));
                return bitmap == IntPtr.Zero ? unchecked((int)0x80004005) : 0;
            }
            catch (Exception ex) { return Marshal.GetHRForException(ex); }
        }
    }

    internal struct V3
    {
        public double X, Y, Z;
        public V3(double x, double y, double z) { X = x; Y = y; Z = z; }
        public static V3 operator +(V3 a, V3 b) { return new V3(a.X + b.X, a.Y + b.Y, a.Z + b.Z); }
        public static V3 operator -(V3 a, V3 b) { return new V3(a.X - b.X, a.Y - b.Y, a.Z - b.Z); }
        public static V3 operator *(V3 a, double s) { return new V3(a.X * s, a.Y * s, a.Z * s); }
        public static double Dot(V3 a, V3 b) { return a.X * b.X + a.Y * b.Y + a.Z * b.Z; }
        public static V3 Cross(V3 a, V3 b) { return new V3(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X); }
        public V3 Unit() { var n = Math.Sqrt(X * X + Y * Y + Z * Z); return n < 1e-12 ? new V3(0, 0, 1) : new V3(X / n, Y / n, Z / n); }
    }

    internal sealed class Tri { public V3 A, B, C; public Tri(V3 a, V3 b, V3 c) { A = a; B = b; C = c; } }
    internal sealed class ComponentRef { public string ObjectId; public string Path; public double[] Transform; }
    internal sealed class Part { public List<V3> Vertices = new List<V3>(); public List<int[]> Faces = new List<int[]>(); public List<ComponentRef> Components = new List<ComponentRef>(); }

    internal static class ModelReader
    {
        private static readonly Regex VertexPattern = new Regex(@"\bvertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", RegexOptions.IgnoreCase | RegexOptions.Compiled);
        private const string StartPartRelationship = "/3dmanufacturing/2013/01/3dmodel";

        public static List<Tri> Read(byte[] data)
        {
            if (data.Length >= 4 && data[0] == 0x50 && data[1] == 0x4b)
                return Read3mf(data);

            // Binary STL may legally start with "solid"; use its length/count
            // structure before checking for ASCII text.
            if (data.Length >= 84)
            {
                uint triangleCount = BitConverter.ToUInt32(data, 80);
                long binaryLength = 84L + triangleCount * 50L;
                if (triangleCount > 0 && binaryLength <= data.Length)
                    return ReadBinaryStl(data, (int)triangleCount);
            }
            return ReadAsciiStl(data);
        }

        private static bool LooksLikeAsciiStl(byte[] data)
        {
            if (data.Length < 16) return false;
            int sampleLength = Math.Min(data.Length, 64 * 1024);
            string header = Encoding.UTF8.GetString(data, 0, sampleLength).TrimStart('\uFEFF', ' ', '\t', '\r', '\n');
            return header.StartsWith("solid", StringComparison.OrdinalIgnoreCase)
                && header.IndexOf("facet", StringComparison.OrdinalIgnoreCase) >= 0
                && VertexPattern.IsMatch(header);
        }

        private static List<Tri> ReadBinaryStl(byte[] data, int count)
        {
            int sampleStep = Math.Max(1, (count + 7999) / 8000);
            var result = new List<Tri>(Math.Min(count, 8000));
            for (int i = 0, offset = 84; i < count; i++, offset += 50)
            {
                if (i % sampleStep != 0) continue;
                V3 a = ReadVec(data, offset + 12);
                V3 b = ReadVec(data, offset + 24);
                V3 c = ReadVec(data, offset + 36);
                if (Finite(a) && Finite(b) && Finite(c))
                    result.Add(new Tri(a, b, c));
            }
            return result;
        }

        private static bool Finite(V3 p)
        {
            return !double.IsNaN(p.X) && !double.IsInfinity(p.X)
                && !double.IsNaN(p.Y) && !double.IsInfinity(p.Y)
                && !double.IsNaN(p.Z) && !double.IsInfinity(p.Z);
        }

        private static V3 ReadVec(byte[] data, int offset) { return new V3(BitConverter.ToSingle(data, offset), BitConverter.ToSingle(data, offset + 4), BitConverter.ToSingle(data, offset + 8)); }

        private static List<Tri> ReadAsciiStl(byte[] data)
        {
            string text = Encoding.UTF8.GetString(data);
            var vertices = VertexPattern.Matches(text);
            int triangleCount = vertices.Count / 3;
            int sampleStep = Math.Max(1, (triangleCount + 7999) / 8000);
            var result = new List<Tri>(Math.Min(triangleCount, 8001));
            for (int i = 0; i + 2 < vertices.Count; i += 3 * sampleStep)
                result.Add(new Tri(ParseVec(vertices[i]), ParseVec(vertices[i + 1]), ParseVec(vertices[i + 2])));
            return result;
        }

        private static V3 ParseVec(Match match)
        {
            return new V3(
            double.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture),
            double.Parse(match.Groups[2].Value, CultureInfo.InvariantCulture),
            double.Parse(match.Groups[3].Value, CultureInfo.InvariantCulture));
        }

        private static string Local(XElement e) { return e.Name.LocalName; }
        private static XElement Child(XElement e, string name) { return e.Elements().FirstOrDefault(x => Local(x) == name); }
        private static string Attr(XElement e, string name, string fallback = "")
        {
            var attribute = e.Attributes().FirstOrDefault(a => a.Name.LocalName == name);
            return attribute == null ? fallback : attribute.Value;
        }

        private static List<Tri> Read3mf(byte[] data)
        {
            using (var stream = new MemoryStream(data, false))
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Read, false))
            {
                var entries = zip.Entries.ToDictionary(e => e.FullName.Replace('\\', '/').ToLowerInvariant(), e => e, StringComparer.OrdinalIgnoreCase);
                ZipArchiveEntry model = null;
                ZipArchiveEntry rels;
                if (entries.TryGetValue("_rels/.rels", out rels))
                {
                    XDocument relDoc;
                    using (var rs = rels.Open()) relDoc = XDocument.Load(rs);
                    var target = relDoc.Descendants().FirstOrDefault(e => Local(e) == "Relationship" &&
                        Attr(e, "Type").EndsWith(StartPartRelationship, StringComparison.OrdinalIgnoreCase) &&
                        !string.Equals(Attr(e, "TargetMode"), "External", StringComparison.OrdinalIgnoreCase));
                    if (target != null)
                    {
                        string name = Uri.UnescapeDataString(Attr(target, "Target")).TrimStart('/').Replace('\\', '/');
                        entries.TryGetValue(name, out model);
                    }
                }
                if (model == null) entries.TryGetValue("3d/3dmodel.model", out model);
                if (model == null) model = zip.Entries.FirstOrDefault(e => e.FullName.StartsWith("3D/", StringComparison.OrdinalIgnoreCase) && e.FullName.EndsWith(".model", StringComparison.OrdinalIgnoreCase));
                if (model == null) return new List<Tri>();

                string rootPath = model.FullName.Replace('\\', '/');
                var modelCache = new Dictionary<string, Dictionary<string, Part>>(StringComparer.OrdinalIgnoreCase);
                var rootObjects = ParseModel(model);
                modelCache[rootPath] = rootObjects;
                XDocument doc;
                using (var ms = model.Open()) doc = XDocument.Load(ms);
                XElement build = doc.Descendants().FirstOrDefault(e => Local(e) == "build");
                var result = new List<Tri>();
                if (build != null)
                    foreach (var item in build.Elements().Where(e => Local(e) == "item"))
                    {
                        string itemModel = string.IsNullOrWhiteSpace(Attr(item, "path")) ? rootPath : ResolveModelPath(Attr(item, "path"), rootPath, entries);
                        if (!string.IsNullOrEmpty(itemModel))
                            Expand(Attr(item, "objectid"), Transform(Attr(item, "transform")), itemModel, entries, modelCache, result, new HashSet<string>(), 0);
                    }
                if (result.Count == 0)
                    foreach (var item in rootObjects.Where(x => x.Value.Faces.Count > 0))
                        Expand(item.Key, Identity(), rootPath, entries, modelCache, result, new HashSet<string>(), 0);
                return result;
            }
        }

        private static Dictionary<string, Part> ParseModel(ZipArchiveEntry model)
        {
            var objects = new Dictionary<string, Part>();
            XDocument doc;
            using (var stream = model.Open()) doc = XDocument.Load(stream);
            XElement resources = doc.Descendants().FirstOrDefault(e => Local(e) == "resources");
            if (resources == null) return objects;
            foreach (var obj in resources.Elements().Where(e => Local(e) == "object"))
            {
                string id = Attr(obj, "id");
                var part = new Part();
                XElement mesh = Child(obj, "mesh");
                if (mesh != null)
                {
                    XElement vertices = Child(mesh, "vertices");
                    if (vertices != null)
                        foreach (var v in vertices.Elements().Where(e => Local(e) == "vertex"))
                            part.Vertices.Add(new V3(Number(Attr(v, "x")), Number(Attr(v, "y")), Number(Attr(v, "z"))));
                    XElement faces = Child(mesh, "triangles");
                    if (faces != null)
                        foreach (var t in faces.Elements().Where(e => Local(e) == "triangle"))
                            part.Faces.Add(new[] { Integer(Attr(t, "v1", "-1")), Integer(Attr(t, "v2", "-1")), Integer(Attr(t, "v3", "-1")) });
                }
                XElement components = Child(obj, "components");
                if (components != null)
                    foreach (var c in components.Elements().Where(e => Local(e) == "component"))
                        part.Components.Add(new ComponentRef { ObjectId = Attr(c, "objectid"), Path = Attr(c, "path"), Transform = Transform(Attr(c, "transform")) });
                objects[id] = part;
            }
            return objects;
        }

        private static string ResolveModelPath(string path, string currentModel, Dictionary<string, ZipArchiveEntry> entries)
        {
            path = Uri.UnescapeDataString(path).Replace('\\', '/');
            string combined = path.StartsWith("/", StringComparison.Ordinal)
                ? path.TrimStart('/')
                : Path.GetDirectoryName(currentModel).Replace('\\', '/') + "/" + path;
            var segments = new List<string>();
            foreach (string segment in combined.Split('/'))
            {
                if (segment == "" || segment == ".") continue;
                if (segment == "..")
                {
                    if (segments.Count == 0) return "";
                    segments.RemoveAt(segments.Count - 1);
                }
                else segments.Add(segment);
            }
            string normalized = string.Join("/", segments);
            ZipArchiveEntry entry;
            return entries.TryGetValue(normalized, out entry) ? entry.FullName.Replace('\\', '/') : "";
        }

        private static double Number(string s) { return double.Parse(s, CultureInfo.InvariantCulture); }
        private static int Integer(string s) { return int.Parse(s, CultureInfo.InvariantCulture); }
        private static double[] Identity() { return new double[] { 1,0,0,0,1,0,0,0,1,0,0,0 }; }
        private static double[] Transform(string text)
        {
            if (string.IsNullOrWhiteSpace(text)) return Identity();
            var values = text.Split((char[])null, StringSplitOptions.RemoveEmptyEntries).Select(x => Number(x)).ToArray();
            return values.Length == 12 ? values : Identity();
        }
        private static V3 Apply(V3 p, double[] m)
        {
            return new V3(
            m[0] * p.X + m[3] * p.Y + m[6] * p.Z + m[9],
            m[1] * p.X + m[4] * p.Y + m[7] * p.Z + m[10],
            m[2] * p.X + m[5] * p.Y + m[8] * p.Z + m[11]);
        }
        private static double[] Compose(double[] outer, double[] inner)
        {
            var output = new double[12];
            for (int row = 0; row < 3; row++)
                for (int col = 0; col < 3; col++)
                    output[row + col * 3] = outer[row] * inner[col * 3] + outer[row + 3] * inner[col * 3 + 1] + outer[row + 6] * inner[col * 3 + 2];
            var shift = Apply(new V3(inner[9], inner[10], inner[11]), outer);
            output[9] = shift.X; output[10] = shift.Y; output[11] = shift.Z;
            return output;
        }
        private static void Expand(string id, double[] matrix, string modelPath, Dictionary<string, ZipArchiveEntry> entries,
            Dictionary<string, Dictionary<string, Part>> modelCache, List<Tri> result, HashSet<string> stack, int depth)
        {
            if (depth > 64 || result.Count >= 1000000) return;
            Dictionary<string, Part> objects;
            if (!modelCache.TryGetValue(modelPath, out objects))
            {
                ZipArchiveEntry model;
                if (!entries.TryGetValue(modelPath, out model)) return;
                objects = ParseModel(model);
                modelCache[modelPath] = objects;
            }
            Part part;
            string stackKey = modelPath + "|" + id;
            if (stack.Contains(stackKey) || !objects.TryGetValue(id, out part)) return;
            stack.Add(stackKey);
            foreach (var face in part.Faces)
            {
                if (face[0] < 0 || face[1] < 0 || face[2] < 0 || face[0] >= part.Vertices.Count || face[1] >= part.Vertices.Count || face[2] >= part.Vertices.Count) continue;
                result.Add(new Tri(Apply(part.Vertices[face[0]], matrix), Apply(part.Vertices[face[1]], matrix), Apply(part.Vertices[face[2]], matrix)));
                if (result.Count >= 1000000) break;
            }
            foreach (var component in part.Components)
            {
                if (result.Count >= 1000000) break;
                string childModel = string.IsNullOrWhiteSpace(component.Path)
                    ? modelPath
                    : ResolveModelPath(component.Path, modelPath, entries);
                if (!string.IsNullOrEmpty(childModel))
                    Expand(component.ObjectId, Compose(matrix, component.Transform), childModel, entries, modelCache, result, stack, depth + 1);
            }
            stack.Remove(stackKey);
        }
    }

    internal static class Rasterizer
    {
        private struct P2 { public double X, Y, Z; public P2(double x, double y, double z) { X=x; Y=y; Z=z; } }
        private struct ProjectedTri { public P2[] Points; public V3 Normal; public ProjectedTri(P2[] points, V3 normal) { Points=points; Normal=normal; } }
        public static IntPtr Render(List<Tri> triangles, int size)
        {
            V3 low = new V3(double.PositiveInfinity,double.PositiveInfinity,double.PositiveInfinity);
            V3 high = new V3(double.NegativeInfinity,double.NegativeInfinity,double.NegativeInfinity);
            foreach (var t in triangles) foreach (var p in new[] { t.A,t.B,t.C })
            { low.X=Math.Min(low.X,p.X); low.Y=Math.Min(low.Y,p.Y); low.Z=Math.Min(low.Z,p.Z); high.X=Math.Max(high.X,p.X); high.Y=Math.Max(high.Y,p.Y); high.Z=Math.Max(high.Z,p.Z); }
            V3 center = (low + high) * 0.5;
            double yaw = Math.PI * 0.25, pitch = Math.PI * 0.20;
            V3 right = new V3(-Math.Sin(yaw), Math.Cos(yaw), 0);
            V3 up = new V3(-Math.Cos(yaw)*Math.Sin(pitch), -Math.Sin(yaw)*Math.Sin(pitch), Math.Cos(pitch));
            V3 view = new V3(Math.Cos(yaw)*Math.Cos(pitch), Math.Sin(yaw)*Math.Cos(pitch), Math.Sin(pitch));
            var projected = new List<ProjectedTri>(Math.Min(triangles.Count, 20000));
            int step = Math.Max(1, triangles.Count / 8000);
            double maxAbs = 1e-9;
            for (int i=0; i<triangles.Count; i+=step)
            {
                var t=triangles[i];
                P2[] p = { Project(t.A-center,right,up,view), Project(t.B-center,right,up,view), Project(t.C-center,right,up,view) };
                foreach(var q in p) maxAbs=Math.Max(maxAbs,Math.Max(Math.Abs(q.X),Math.Abs(q.Y)));
                projected.Add(new ProjectedTri(p, V3.Cross(t.B-t.A,t.C-t.A).Unit()));
            }
            double scale=(size*0.78)/(2*maxAbs);
            var pixels=new byte[size*size*4];
            var depth=new float[size*size];
            for(int i=0;i<depth.Length;i++) depth[i]=float.NegativeInfinity;
            V3 light=new V3(-0.45,0.65,0.8).Unit();
            foreach(var face in projected)
            {
                var p=face.Points;
                double x0=size*0.5+p[0].X*scale, y0=size*0.5-p[0].Y*scale;
                double x1=size*0.5+p[1].X*scale, y1=size*0.5-p[1].Y*scale;
                double x2=size*0.5+p[2].X*scale, y2=size*0.5-p[2].Y*scale;
                double denom=(y1-y2)*(x0-x2)+(x2-x1)*(y0-y2);
                if(Math.Abs(denom)<1e-10) continue;
                int minX=Math.Max(0,(int)Math.Floor(Math.Min(x0,Math.Min(x1,x2))));
                int maxX=Math.Min(size-1,(int)Math.Ceiling(Math.Max(x0,Math.Max(x1,x2))));
                int minY=Math.Max(0,(int)Math.Floor(Math.Min(y0,Math.Min(y1,y2))));
                int maxY=Math.Min(size-1,(int)Math.Ceiling(Math.Max(y0,Math.Max(y1,y2))));
                // Face color remains consistent; calculate a modest directional shade per triangle.
                double intensity=0.42+0.58*Math.Abs(V3.Dot(face.Normal,light));
                byte red=(byte)(57*intensity), green=(byte)(194*intensity), blue=(byte)(174*intensity);
                for(int y=minY;y<=maxY;y++) for(int x=minX;x<=maxX;x++)
                {
                    double w0=((y1-y2)*(x-x2)+(x2-x1)*(y-y2))/denom;
                    double w1=((y2-y0)*(x-x2)+(x0-x2)*(y-y2))/denom;
                    double w2=1-w0-w1;
                    if(w0 < -1e-6 || w1 < -1e-6 || w2 < -1e-6) continue;
                    float z=(float)(w0*p[0].Z+w1*p[1].Z+w2*p[2].Z);
                    int pos=y*size+x;
                    if(z<=depth[pos]) continue;
                    depth[pos]=z;
                    int offset=pos*4;
                    pixels[offset]=blue; pixels[offset+1]=green; pixels[offset+2]=red; pixels[offset+3]=255;
                }
            }
            var bitmap=new Bitmap(size,size,PixelFormat.Format32bppArgb);
            var bits=bitmap.LockBits(new Rectangle(0,0,size,size),ImageLockMode.WriteOnly,PixelFormat.Format32bppArgb);
            Marshal.Copy(pixels,0,bits.Scan0,pixels.Length);
            bitmap.UnlockBits(bits);
            IntPtr hBitmap=bitmap.GetHbitmap(Color.Transparent);
            bitmap.Dispose();
            return hBitmap;
        }
        private static P2 Project(V3 p,V3 right,V3 up,V3 view) { return new P2(V3.Dot(p,right),V3.Dot(p,up),V3.Dot(p,view)); }
    }
}

