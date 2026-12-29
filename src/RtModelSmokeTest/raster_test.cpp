// Tests for RtModel/include/PolygonRaster.h, the portable stand-in for the
// GDI Polygon() call behind structure region masks.
//
// The first group has hand-worked answers and runs everywhere. On Windows the
// same polygons, plus random ones, are also drawn by GDI and compared pixel
// for pixel: that is the check that masks (and so DVHs) match across platforms.

#ifdef _WIN32
#include <windows.h>
#endif

#include <cstdio>
#include <random>
#include <string>
#include <vector>

#include "PolygonRaster.h"

namespace {

int g_failures = 0;

std::string draw(const std::vector<std::vector<dH::RasterPoint>>& polygons, int w, int h)
{
    std::vector<unsigned char> mask((size_t) w * h, 0);
    for (const auto& p : polygons)
        dH::RasterizePolygon(p, w, h, mask);
    std::string s;
    for (int y = 0; y < h; ++y)
    {
        for (int x = 0; x < w; ++x)
            s += mask[(size_t) y * w + x] ? '#' : '.';
        s += '\n';
    }
    return s;
}

void check(const char* name, const std::string& got, const std::string& expected)
{
    const bool ok = got == expected;
    std::printf("%s %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok)
    {
        ++g_failures;
        std::printf("got:\n%sexpected:\n%s", got.c_str(), expected.c_str());
    }
}

#ifdef _WIN32
std::string drawGdi(const std::vector<dH::RasterPoint>& polygon, int w, int h)
{
    HDC dc = ::CreateCompatibleDC(NULL);
    HBITMAP bitmap = ::CreateBitmap(w, h, 1, 1, NULL);
    HGDIOBJ old = ::SelectObject(dc, bitmap);
    ::PatBlt(dc, 0, 0, w, h, BLACKNESS);
    ::SelectObject(dc, ::GetStockObject(WHITE_PEN));
    ::SelectObject(dc, ::GetStockObject(WHITE_BRUSH));
    std::vector<POINT> points;
    for (const auto& p : polygon)
        points.push_back(POINT{p.x, p.y});
    ::Polygon(dc, points.data(), (int) points.size());
    std::string s;
    for (int y = 0; y < h; ++y)
    {
        for (int x = 0; x < w; ++x)
            s += ::GetPixel(dc, x, y) != 0 ? '#' : '.';
        s += '\n';
    }
    ::SelectObject(dc, old);
    ::DeleteObject(bitmap);
    ::DeleteDC(dc);
    return s;
}
#endif

}  // namespace

int main()
{
    check("square includes all four edges",
        draw({{{1, 1}, {3, 1}, {3, 3}, {1, 3}}}, 5, 5),
        ".....\n.###.\n.###.\n.###.\n.....\n");
    check("reversed winding is identical",
        draw({{{1, 3}, {3, 3}, {3, 1}, {1, 1}}}, 5, 5),
        ".....\n.###.\n.###.\n.###.\n.....\n");
    check("right triangle",
        draw({{{0, 0}, {4, 4}, {0, 4}}}, 5, 5),
        "#....\n##...\n###..\n####.\n#####\n");
    check("concave notch stays empty",
        draw({{{0, 0}, {2, 0}, {2, 3}, {4, 3}, {4, 0}, {6, 0}, {6, 5}, {0, 5}}}, 7, 6),
        "###.###\n###.###\n###.###\n#######\n#######\n#######\n");
    check("larger than the image is clipped",
        draw({{{-1000, -1000}, {1000, -1000}, {1000, 1000}, {-1000, 1000}}}, 3, 2),
        "###\n###\n");
    check("wholly outside draws nothing",
        draw({{{10, 10}, {20, 10}, {20, 20}}}, 3, 2), "...\n...\n");
    check("self-overlap follows the even-odd rule",
        draw({{{0, 0}, {6, 0}, {6, 6}, {0, 6}, {0, 0}, {2, 2}, {2, 4}, {4, 4}, {4, 2}, {2, 2}}}, 7, 7),
        "#######\n#######\n#######\n###.###\n#######\n#######\n#######\n");
    check("two polygons form a union, not a hole",
        draw({{{0, 0}, {6, 0}, {6, 6}, {0, 6}}, {{2, 2}, {4, 2}, {4, 4}, {2, 4}}}, 7, 7),
        "#######\n#######\n#######\n#######\n#######\n#######\n#######\n");
    check("fewer than two points draws nothing", draw({{}, {{1, 1}}}, 3, 2), "...\n...\n");

#ifdef _WIN32
    std::mt19937 rng(7);
    std::uniform_int_distribution<int> coord(-8, 72), count(3, 12);
    int mismatches = 0;
    for (int trial = 0; trial < 2000; ++trial)
    {
        std::vector<dH::RasterPoint> p(count(rng));
        for (auto& v : p)
            v = {coord(rng), coord(rng)};
        const std::string a = draw({p}, 64, 64), b = drawGdi(p, 64, 64);
        for (size_t i = 0; i < a.size(); ++i)
            mismatches += a[i] != b[i];
    }
    std::printf("%s GDI comparison: %d mismatched pixels in 2000 polygons\n",
        mismatches ? "FAIL" : "PASS", mismatches);
    g_failures += mismatches != 0;
#else
    std::printf("SKIP GDI comparison (Windows only)\n");
#endif

    return g_failures == 0 ? 0 : 1;
}
