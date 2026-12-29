// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
//////////////////////////////////////////////////////////////////////
// PolygonRaster.h: portable equivalent of the GDI Polygon() call that
//		Structure.cpp uses to turn contours in to region masks
//
// GDI, with a white pen and brush selected, sets the union of
//	- the interior, by the even-odd (ALTERNATE) rule, and
//	- a one pixel wide outline.
// Vertices are integers, as they are for GDI. A lattice point lying exactly
// on an edge is always covered by the outline, so the only freedom left is
// which pixel an outline takes when it passes exactly half way between two.
// Here such ties go to the lower coordinate; that choice has not been
// checked against GDI (RtModelSmokeTest/raster_test.cpp does so on Windows).
//////////////////////////////////////////////////////////////////////
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <vector>

namespace dH
{

struct RasterPoint
{
	int x;
	int y;
};

// floor(num / den) for den > 0
inline std::int64_t FloorDiv(std::int64_t num, std::int64_t den)
{
	std::int64_t quot = num / den;
	return (num % den < 0) ? quot - 1 : quot;
}

// sets (never clears) the pixels of a row-major nWidth x nHeight mask that
//	are covered by the closed polygon; parts outside the mask are clipped
inline void RasterizePolygon(const std::vector<RasterPoint>& arrPoints,
	int nWidth, int nHeight, std::vector<unsigned char>& arrMask)
{
	const std::size_t nCount = arrPoints.size();

	// as for GDI, fewer than two vertices draws nothing
	if (nCount < 2 || nWidth <= 0 || nHeight <= 0)
		return;

	// interior: between successive pairs of crossings on each scan line
	std::vector<double> arrCrossings;
	for (int nY = 0; nY < nHeight; nY++)
	{
		arrCrossings.clear();
		for (std::size_t nAt = 0; nAt < nCount; nAt++)
		{
			const RasterPoint& p = arrPoints[nAt];
			const RasterPoint& q = arrPoints[(nAt + 1) % nCount];

			// half-open in y, so a shared vertex is counted once
			if ((p.y <= nY) != (q.y <= nY))
			{
				arrCrossings.push_back(p.x + ((double) nY - p.y)
					* ((double) q.x - p.x) / ((double) q.y - p.y));
			}
		}
		std::sort(arrCrossings.begin(), arrCrossings.end());

		for (std::size_t nAt = 0; nAt + 1 < arrCrossings.size(); nAt += 2)
		{
			// clamp before converting, as contours may be far outside
			const double left = std::max(arrCrossings[nAt], 0.0);
			const double right = std::min(arrCrossings[nAt+1], nWidth - 1.0);
			for (int nX = (int) left; nX <= (int) right; nX++)
			{
				// strictly inside; points on the edge belong to the outline
				if (nX > arrCrossings[nAt] && nX < arrCrossings[nAt+1])
					arrMask[(std::size_t) nY * nWidth + nX] = 1;
			}
		}
	}

	// outline: one pixel per step along the major axis
	for (std::size_t nAt = 0; nAt < nCount; nAt++)
	{
		RasterPoint p = arrPoints[nAt];
		RasterPoint q = arrPoints[(nAt + 1) % nCount];

		const std::int64_t absX = std::llabs((long long) q.x - p.x);
		const std::int64_t absY = std::llabs((long long) q.y - p.y);
		const bool bMajorX = absX >= absY;

		// order the ends, so the result does not depend on direction
		if (bMajorX ? (q.x < p.x) : (q.y < p.y))
			std::swap(p, q);

		const std::int64_t major0 = bMajorX ? p.x : p.y;
		const std::int64_t major1 = bMajorX ? q.x : q.y;
		const std::int64_t minor0 = bMajorX ? p.y : p.x;
		const std::int64_t minor1 = bMajorX ? q.y : q.x;
		const std::int64_t length = major1 - major0;
		const std::int64_t majorSize = bMajorX ? nWidth : nHeight;
		const std::int64_t minorSize = bMajorX ? nHeight : nWidth;

		const std::int64_t first = std::max<std::int64_t>(major0, 0);
		const std::int64_t last = std::min<std::int64_t>(major1, majorSize - 1);
		for (std::int64_t major = first; major <= last; major++)
		{
			// nearest pixel on the minor axis: ceil(exact - 1/2)
			std::int64_t minor = minor0;
			if (length > 0)
			{
				minor -= FloorDiv(
					length - 2 * (major - major0) * (minor1 - minor0),
					2 * length);
			}
			if (minor >= 0 && minor < minorSize)
			{
				const std::int64_t x = bMajorX ? major : minor;
				const std::int64_t y = bMajorX ? minor : major;
				arrMask[(std::size_t) (y * nWidth + x)] = 1;
			}
		}
	}

}	// RasterizePolygon

}	// namespace dH
