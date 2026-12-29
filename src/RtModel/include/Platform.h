// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
//////////////////////////////////////////////////////////////////////
// Platform.h: shims for building RtModel without MSVC / Win32
//
// On Windows this only defines PATH_SEPARATOR: stdafx.h supplies the real
// names. Elsewhere it maps the few Win32 types and MSVC CRT functions RtModel
// uses on to standard C++, so the shared sources need no #ifdefs.
//////////////////////////////////////////////////////////////////////
#pragma once

// as a string literal, for pasting in to file name formats
#ifdef _WIN32
#define PATH_SEPARATOR "\\"
#else
#define PATH_SEPARATOR "/"
#endif

#ifndef _WIN32

#include <cerrno>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>

typedef int BOOL;
typedef std::uint32_t COLORREF;

#ifndef TRUE
#define TRUE 1
#endif
#ifndef FALSE
#define FALSE 0
#endif

#ifndef RGB
#define RGB(r, g, b) \
	((COLORREF) (((r) & 0xff) | (((g) & 0xff) << 8) | (((b) & 0xff) << 16)))
#endif

#ifndef __forceinline
#define __forceinline inline __attribute__((always_inline))
#endif

#ifndef __max
#define __max(a, b) (((a) > (b)) ? (a) : (b))
#endif
#ifndef __min
#define __min(a, b) (((a) < (b)) ? (a) : (b))
#endif

inline int _finite(double value) { return std::isfinite(value) ? 1 : 0; }

inline int fopen_s(std::FILE **ppFile, const char *pszName, const char *pszMode)
{
	*ppFile = std::fopen(pszName, pszMode);
	return (*ppFile != NULL) ? 0 : errno;
}

inline int strcpy_s(char *pszDst, std::size_t nSize, const char *pszSrc)
{
	if (std::strlen(pszSrc) >= nSize)
	{
		if (nSize > 0) pszDst[0] = '\0';
		return ERANGE;
	}
	std::strcpy(pszDst, pszSrc);
	return 0;
}

#define sprintf_s(BUFFER, SIZE, ...) std::snprintf((BUFFER), (SIZE), __VA_ARGS__)

// The *scanf_s forms take a buffer size after each %s / %[ argument. Every
// RtModel call has at most one such conversion, as its last, so the size is
// a surplus trailing argument, which the standard functions ignore. A call
// that breaks that pattern must not go through these macros.
#define fscanf_s std::fscanf
#define sscanf_s std::sscanf

#endif	// !_WIN32
