// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: BrimstoneView.cpp 640 2009-06-13 05:06:50Z dglane001 $
#include "stdafx.h"
#include "Brimstone.h"

#include <HistogramDataSeries.h>
#ifdef USE_RTOPT
#include <TargetDVHSeries.h>
#include <KLDivTerm.h>
#include <PlanPyramid.h>
#endif

#include "BrimstoneDoc.h"
#include "BrimstoneView.h"
#include "PrescriptionToolbar.h"
#include "MainFrm.h"

#ifdef _DEBUG
#define new DEBUG_NEW
#undef THIS_FILE
static char THIS_FILE[] = __FILE__;
#endif


/////////////////////////////////////////////////////////////////////////////
// Shows <exe dir>\webassets\<name>\index.html in a web panel. The folder is
//	mapped to the virtual host "<name>.assets", so that the page can load other
//	files from beside it (as the planar view does with vtk.js).
static void NavigateToAsset(CWebView2Host& web, const std::wstring& name)
{
	wchar_t exePath[MAX_PATH] = { 0 };
	GetModuleFileNameW(NULL, exePath, MAX_PATH);
	std::wstring dir(exePath);
	const size_t slash = dir.find_last_of(L"\\/");
	if (slash != std::wstring::npos)
		dir.resize(slash);
	const std::wstring assets = dir + L"\\webassets\\" + name;

	if (GetFileAttributesW((assets + L"\\index.html").c_str()) == INVALID_FILE_ATTRIBUTES)
	{
		// say so in the panel, which would otherwise just be blank
		const std::wstring html =
			L"<body style=\"background:#0b0b0f;color:#ff8080;font:13px 'Segoe UI',sans-serif\">"
			L"<p>webassets\\" + name + L"\\index.html was not found.</p>"
			L"<p>Copy the webassets folder from src\\Brimstone to the folder that "
			L"contains Brimstone.exe, then restart Brimstone.</p></body>";
		web.NavigateToString(html.c_str());
		return;
	}

	const std::wstring host = name + L".assets";
	web.SetVirtualHostMapping(host.c_str(), assets.c_str());
	web.Navigate((L"https://" + host + L"/index.html").c_str());
}

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneView

IMPLEMENT_DYNCREATE(CBrimstoneView, CView)

BEGIN_MESSAGE_MAP(CBrimstoneView, CView)
	//{{AFX_MSG_MAP(CBrimstoneView)
	ON_WM_CREATE()
	ON_WM_SIZE()
	ON_WM_TIMER()
	ON_MESSAGE(WM_OPTIMIZER_UPDATE, OnOptimizerThreadUpdate)
	ON_MESSAGE(WM_OPTIMIZER_STOP, OnOptimizerThreadDone)
	ON_MESSAGE(WM_OPTIMIZER_DONE, OnOptimizerThreadDone)
	//}}AFX_MSG_MAP
	// Standard printing commands
	ON_COMMAND(ID_FILE_PRINT, CView::OnFilePrint)
	ON_COMMAND(ID_FILE_PRINT_DIRECT, CView::OnFilePrint)
	ON_COMMAND(ID_FILE_PRINT_PREVIEW, CView::OnFilePrintPreview)
	ON_COMMAND(IDC_BTNOPTIMIZE, &CBrimstoneView::OnOptimize)
	ON_UPDATE_COMMAND_UI(IDC_BTNOPTIMIZE, &CBrimstoneView::OnUpdateOptimize)
	ON_WM_DESTROY()
	ON_COMMAND(ID_VIEW_SCANBEAMLETS, &CBrimstoneView::OnViewScanbeamlets)
END_MESSAGE_MAP()

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneView construction/destruction

/////////////////////////////////////////////////////////////////////////////
CBrimstoneView::CBrimstoneView()
	: m_pOptThread(NULL)
	, m_bOptimizerRun(false)
	, m_planarSliceK(-1)	// -1 => center on first CT feed
	// , m_pIterDS(NULL)
{
	m_pOptThread = static_cast<COptThread*>(
		AfxBeginThread(RUNTIME_CLASS(COptThread), 
			THREAD_PRIORITY_BELOW_NORMAL,	// priority
			0,								// stack size
			CREATE_SUSPENDED				// flags
		));
	m_pOptThread->m_bAutoDelete = true;
	m_pOptThread->SetMsgTarget(this);
	m_pOptThread->ResumeThread();
}

/////////////////////////////////////////////////////////////////////////////
CBrimstoneView::~CBrimstoneView()
{
}

/////////////////////////////////////////////////////////////////////////////
BOOL 
	CBrimstoneView::PreCreateWindow(CREATESTRUCT& cs)
{
	// TODO: Modify the Window class or styles here by modifying
	//  the CREATESTRUCT cs

	return CView::PreCreateWindow(cs);
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::AddHistogram(dH::Structure * pStruct)
	// generates a histogram for the specified structure
{
	CHistogram *pHisto = GetDocument()->m_pPlan->GetHistogram(pStruct, true);
	ASSERT(pHisto != NULL);

	CHistogramDataSeries::Pointer pHistogramSeries = CHistogramDataSeries::New();
	pHistogramSeries->SetHistogram(pHisto);

	pHistogramSeries->m_pGraph = &m_graphDVH;
	pHistogramSeries->SetColor(pStruct->GetColor());

	CDataSeries::Pointer pSeries = pHistogramSeries;
	m_graphDVH.AddDataSeries(pSeries);
	m_graphDVH.AutoScale();
	m_graphDVH.SetAxesMin(MakeVector<2>(0.0f, 0.0f));
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::RemoveHistogram(dH::Structure * pStruct)
	// removes histogram for designated structure
{
	CHistogram *pHisto = GetDocument()->m_pPlan->GetHistogram(pStruct, false);
	ASSERT(pHisto != NULL);

	for (int nAt = 0; nAt < m_graphDVH.GetDataSeriesCount(); nAt++)
	{
		CHistogramDataSeries *pSeries = 
			static_cast<CHistogramDataSeries *>(m_graphDVH.GetDataSeriesAt(nAt));
		if (pSeries->GetHistogram() == pHisto)
		{
			m_graphDVH.RemoveDataSeries(nAt);
			m_graphDVH.AutoScale();
			m_graphDVH.SetAxesMin(MakeVector<2>(0.0f, 0.0f));
		}
	}
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::OnContoursChanged(dH::Structure * pStruct)
	// updates the regions, DVHs, and display after an edit
{
	pStruct->ContoursChanged();
	OnRegionsChanged();
	SendContoursToPlanar();
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::OnRegionsChanged()
	// updates the DVHs and display for the new regions
{
	GetDocument()->m_pPlan->UpdateHistoRegions();

	UpdateDvhView();
	RedrawWindow(NULL, NULL, RDW_INVALIDATE | RDW_UPDATENOW);
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::AddStructTerm(dH::VOITerm * pVOIT)
	// add new structure term
{
#ifdef USE_RTOPT
	// add to the prescription object
	GetDocument()->m_pOptimizer->/*GetPrescription(0)->*/AddStructureTerm(pVOIT);
	GetDocument()->SetModifiedFlag(TRUE);

	AddTargetCurve((dH::KLDivTerm*)pVOIT);
#endif
}

/////////////////////////////////////////////////////////////////////////////
void
	CBrimstoneView::AddTargetCurve(dH::KLDivTerm * pKLDT)
	// adds the target curve for a term that is already part of the prescription
{
#ifdef USE_RTOPT
	// get the struct
	dH::Structure *pStruct = pKLDT->GetVOI();

	// form the data series
	CTargetDVHSeries::Pointer pTargetDvhSeries = CTargetDVHSeries::New();
	pTargetDvhSeries->SetForKLDivTerm(pKLDT);
	pTargetDvhSeries->OnKLDTChanged();

	pTargetDvhSeries->SetColor(pStruct->GetColor());
	pTargetDvhSeries->SetPenStyle(PS_DASHDOT);
	pTargetDvhSeries->SetHasHandles(TRUE);

	CDataSeries::Pointer pSeries = pTargetDvhSeries;
	m_graphDVH.AddDataSeries(pSeries);
#endif
}

/////////////////////////////////////////////////////////////////////////////
// WebView2 DVH view: data feed (C++ -> page) and edit handling (page -> C++)

static CString ColorToHex(COLORREF c)
{
	CString s;
	s.Format(_T("#%02x%02x%02x"), GetRValue(c), GetGValue(c), GetBValue(c));
	return s;
}

void CBrimstoneView::SendStructuresToDvh()
{
#ifdef USE_RTOPT
	CBrimstoneDoc *pDoc = GetDocument();
	if (pDoc == NULL || !pDoc->m_pSeries)
		return;
	dH::PlanOptimizer *pOpt = pDoc->m_pOptimizer.get();
	dH::Prescription *pPresc0 = (pOpt != NULL) ? pOpt->GetPrescription(0) : NULL;

	CString js = _T("setStructures([");
	const int n = pDoc->m_pSeries->GetStructureCount();
	for (int i = 0; i < n; i++)
	{
		dH::Structure *pStruct = pDoc->m_pSeries->GetStructureAt(i);
		double mn = 0.0, mx = 0.0, wt = 0.0;
		dH::VOITerm *pVOIT = (pPresc0 != NULL) ? pPresc0->GetStructureTerm(pStruct) : NULL;
		if (pVOIT != NULL)
		{
			wt = pVOIT->GetWeight();
			dH::KLDivTerm *pKL = dynamic_cast<dH::KLDivTerm*>(pVOIT);
			if (pKL != NULL) { mn = pKL->GetMinDose() * 100.0; mx = pKL->GetMaxDose() * 100.0; }
		}

		// a structure that gives way to others can have nothing left for a DVH
		const bool bEmpty = pStruct->GetType() != dH::Structure::eNONE
			&& pStruct->IsRegionEmpty();

		CString name(pStruct->GetName().c_str());
		name.Replace(_T("\\"), _T("\\\\"));
		name.Replace(_T("\""), _T("\\\""));

		CString item;
		item.Format(_T("%s{\"id\":%d,\"name\":\"%s\",\"color\":\"%s\",\"type\":%d,\"min\":%.4g,\"max\":%.4g,\"weight\":%.4g,\"priority\":%d,\"empty\":%s}"),
			(i ? _T(",") : _T("")), i, (LPCTSTR)name, (LPCTSTR)ColorToHex(pStruct->GetColor()),
			(int)pStruct->GetType(), mn, mx, wt, pStruct->GetPriority(),
			(bEmpty ? _T("true") : _T("false")));
		js += item;
	}
	js += _T("])");
	m_webDVH.ExecScript(js);
#endif
}

void CBrimstoneView::UpdateDvhView()
{
	SendStructuresToDvh();
	SendDvhCurvesToDvh();
}

void CBrimstoneView::SendDvhCurvesToDvh()
{
#ifdef USE_RTOPT
	CString js = _T("setDvh([");
	const int cnt = m_graphDVH.GetDataSeriesCount();
	bool first = true;
	for (int i = 0; i < cnt; i++)
	{
		CDataSeries *pS = m_graphDVH.GetDataSeriesAt(i);
		if (pS == NULL)
			continue;
		const bool bTarget = (dynamic_cast<CTargetDVHSeries*>(pS) != NULL);
		const CMatrixNxM<>& m = pS->GetDataMatrix();
		const int nPts = m.GetCols();

		CString pts;
		int emitted = 0;
		for (int c = 0; c < nPts; c++)
		{
			const double x = m[c][0];	// 100 * dose
			const double y = m[c][1];	// volume %
			if (x < 0.0)
				continue;				// the GDI graph clips X<0 too
			CString p;
			p.Format(_T("%s[%.3g,%.3g]"), (emitted ? _T(",") : _T("")), x, y);
			pts += p;
			emitted++;
		}

		CString item;
		item.Format(_T("%s{\"id\":%d,\"color\":\"%s\",\"target\":%s,\"pts\":[%s]}"),
			(first ? _T("") : _T(",")), i, (LPCTSTR)ColorToHex(pS->GetColor()),
			(bTarget ? _T("true") : _T("false")), (LPCTSTR)pts);
		js += item;
		first = false;
	}
	js += _T("])");
	m_webDVH.ExecScript(js);
#endif
}

void CBrimstoneView::OnDvhMessage(const std::wstring & msg)
{
#ifdef USE_RTOPT
	CBrimstoneDoc *pDoc = GetDocument();
	if (pDoc == NULL || !pDoc->m_pSeries)
		return;
	dH::PlanOptimizer *pOpt = pDoc->m_pOptimizer.get();

	// split "cmd|arg|arg..."
	CString s(msg.c_str());
	CStringArray tok;
	int pos = 0;
	for (CString t = s.Tokenize(_T("|"), pos); !t.IsEmpty(); t = s.Tokenize(_T("|"), pos))
		tok.Add(t);
	if (tok.GetSize() < 1)
		return;
	const CString cmd = tok[0];

	// only the colors can be changed while the optimizer is using the prescription.
	//	(The page is locked then, so this is for an edit that was already on its way.)
	if (pDoc->m_bOptimizerRunning && cmd != _T("color"))
	{
		SendStructuresToDvh();
		return;
	}

	dH::Series *pSeries = pDoc->m_pSeries;
	const int nStructs = pSeries->GetStructureCount();

	if (cmd == _T("weight") && tok.GetSize() >= 3 && pOpt != NULL)
	{
		const int id = _wtoi(tok[1]);
		if (id >= 0 && id < nStructs)
		{
			dH::VOITerm *pV = pOpt->GetPrescription(0)->GetStructureTerm(pSeries->GetStructureAt(id));
			if (pV != NULL)
				pV->SetWeight(_wtof(tok[2]));
		}
	}
	else if (cmd == _T("interval") && tok.GetSize() >= 4 && pOpt != NULL)
	{
		const int id = _wtoi(tok[1]);
		const double mn = _wtof(tok[2]), mx = _wtof(tok[3]);
		if (id >= 0 && id < nStructs && mn < mx)
		{
			dH::VOITerm *pV = pOpt->GetPrescription(0)->GetStructureTerm(pSeries->GetStructureAt(id));
			dH::KLDivTerm *pK = dynamic_cast<dH::KLDivTerm*>(pV);
			if (pK != NULL)
				pK->SetInterval((REAL)(mn / 100.0), (REAL)(mx / 100.0), 1.0, TRUE);
		}
	}
	else if (cmd == _T("color") && tok.GetSize() >= 3)
	{
		const int id = _wtoi(tok[1]);
		const unsigned int rgb = wcstoul(tok[2], NULL, 16);
		if (id >= 0 && id < nStructs)
			pSeries->GetStructureAt(id)->SetColor(RGB((rgb >> 16) & 0xff, (rgb >> 8) & 0xff, rgb & 0xff));
	}
	else if (cmd == _T("type") && tok.GetSize() >= 3 && pOpt != NULL)
	{
		const int id = _wtoi(tok[1]);
		const int newType = _wtoi(tok[2]);
		if (id >= 0 && id < nStructs)
		{
			dH::Structure *pStruct = pSeries->GetStructureAt(id);
			dH::Prescription *pP0 = pOpt->GetPrescription(0);
			dH::VOITerm *pV = pP0->GetStructureTerm(pStruct);
			pStruct->SetType((dH::Structure::StructType) newType);

			if (newType == dH::Structure::eNONE)
			{
				if (pV != NULL)
					for (int lvl = 0; lvl < dH::PlanPyramid::MAX_SCALES; lvl++)
						pOpt->GetPrescription(lvl)->RemoveStructureTerm(pStruct);
				RemoveHistogram(pStruct);
			}
			else if (pV == NULL)
			{
				// set weight + interval BEFORE AddStructTerm: it clones the term
				// per pyramid level at call time, so later edits wouldn't propagate
				dH::KLDivTerm::Pointer pKL = dH::KLDivTerm::New();
				pKL->SetVOI(pStruct);
				pKL->SetWeight((REAL)2.5);
				const double d1 = (newType == dH::Structure::eTARGET) ? 0.60 : 0.0;
				const double d2 = (newType == dH::Structure::eTARGET) ? 0.70 : 0.30;
				pKL->SetInterval((REAL)d1, (REAL)d2, 1.0, TRUE);
				AddStructTerm(pKL);		// clones across levels + adds the target curve
				AddHistogram(pStruct);
			}
			pP0->SetElementInclude();
		}
	}
	else if (cmd == _T("order") && tok.GetSize() >= 2)
	{
		int p2 = 0, prio = 0;
		for (CString idt = tok[1].Tokenize(_T(","), p2); !idt.IsEmpty(); idt = tok[1].Tokenize(_T(","), p2))
		{
			const int id = _wtoi(idt);
			if (id >= 0 && id < nStructs)
				pSeries->GetStructureAt(id)->SetPriority(prio);
			prio++;
		}
		pDoc->m_pPlan->UpdateHistoRegions();
	}

	// every one of the commands is an edit
	pDoc->SetModifiedFlag(TRUE);

	// reflect the change back to the page and repaint the image view (colors/regions)
	SendStructuresToDvh();
	SendDvhCurvesToDvh();
	SendContoursToPlanar();		// structure colors may have changed
	RedrawWindow(NULL, NULL, RDW_INVALIDATE);
#endif
}

/////////////////////////////////////////////////////////////////////////////
// WebView2 + vtk.js planar view: CT slice feed + interaction

// minimal base64 encoder (no CRLF) for the raw float32 slice payload
static CStringA Base64Encode(const unsigned char *pData, size_t nBytes)
{
	static const char tbl[] =
		"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	CStringA out;
	out.Preallocate((int)((nBytes + 2) / 3 * 4 + 1));
	size_t i = 0;
	for (; i + 3 <= nBytes; i += 3)
	{
		unsigned int v = (pData[i] << 16) | (pData[i + 1] << 8) | pData[i + 2];
		out += tbl[(v >> 18) & 63]; out += tbl[(v >> 12) & 63];
		out += tbl[(v >> 6) & 63];  out += tbl[v & 63];
	}
	if (i < nBytes)
	{
		unsigned int v = pData[i] << 16;
		const bool two = (i + 1 < nBytes);
		if (two) v |= pData[i + 1] << 8;
		out += tbl[(v >> 18) & 63];
		out += tbl[(v >> 12) & 63];
		out += two ? tbl[(v >> 6) & 63] : '=';
		out += '=';
	}
	return out;
}

void CBrimstoneView::SendCtSliceToPlanar()
{
#ifdef USE_RTOPT
	CBrimstoneDoc *pDoc = GetDocument();
	if (pDoc == NULL || !pDoc->m_pSeries)
		return;
	VolumeReal *pVol = pDoc->m_pSeries->GetDensity();
	if (pVol == NULL)
		return;

	const VolumeReal::SizeType size = pVol->GetBufferedRegion().GetSize();
	const int nx = (int)size[0], ny = (int)size[1], nz = (int)size[2];
	if (nx <= 0 || ny <= 0 || nz <= 0)
		return;

	if (m_planarSliceK < 0 || m_planarSliceK >= nz)
		m_planarSliceK = nz / 2;			// default to the middle slice

	const VolumeReal::SpacingType spacing = pVol->GetSpacing();
	const size_t nPix = (size_t)nx * ny;
	const VOXEL_REAL *pBuf = pVol->GetBufferPointer() + (size_t)m_planarSliceK * nPix;

	// itk buffer is x-fastest then y then z, so slice k is already contiguous
	const CStringA b64 =
		Base64Encode((const unsigned char*)pBuf, nPix * sizeof(VOXEL_REAL));

	// The GDI view maps [level - window, level + window] onto black..white
	//	(pix = 128/window * (v - level) + 128), whereas vtk's colorWindow spans
	//	[level - window/2, level + window/2], so pass twice the GDI window to get
	//	the same contrast. OnPlanarMessage("wl") halves it again on the way back.
	const double win = 2.0 * m_wndPlanarView.m_window[0];
	const double lev = m_wndPlanarView.m_level[0];
	const double worldZ = pVol->GetOrigin()[2] + (double)m_planarSliceK * spacing[2];

	// build the setSliceF32(...) call; the base64 goes in as a wide string
	CString js;
	js.Format(_T("setSliceF32(%d,%d,%.4g,%.4g,%.4g,%.4g,\""),
		nx, ny, spacing[0], spacing[1], win, lev);
	js += CString(b64);		// ASCII base64 -> wide
	CString tail;
	tail.Format(_T("\",%.6g)"), worldZ);
	js += tail;
	m_webPlanar.ExecScript(js);
#endif
}

void CBrimstoneView::SendDoseSliceToPlanar()
{
#ifdef USE_RTOPT
	CBrimstoneDoc *pDoc = GetDocument();
	if (pDoc == NULL || !pDoc->m_pSeries || !pDoc->m_pPlan)
		return;
	VolumeReal *pCt = pDoc->m_pSeries->GetDensity();
	VolumeReal *pDose = pDoc->m_pPlan->GetDoseMatrix();
	if (pCt == NULL || pDose == NULL)
		return;

	const VolumeReal::SizeType dsz = pDose->GetBufferedRegion().GetSize();
	const int nx = (int)dsz[0], ny = (int)dsz[1], nz = (int)dsz[2];
	if (nx <= 0 || ny <= 0 || nz <= 0)
		return;

	const VolumeReal::PointType ctOrg = pCt->GetOrigin();
	const VolumeReal::SpacingType ctSp = pCt->GetSpacing();
	const VolumeReal::PointType dOrg = pDose->GetOrigin();
	const VolumeReal::SpacingType dSp = pDose->GetSpacing();

	// the dose slice that shares the world-z of the currently displayed CT slice
	const double worldZ = ctOrg[2] + (double)m_planarSliceK * ctSp[2];
	int kd = (int)floor((worldZ - dOrg[2]) / dSp[2] + 0.5);
	if (kd < 0) kd = 0;
	if (kd >= nz) kd = nz - 1;

	const size_t nPix = (size_t)nx * ny;
	const VOXEL_REAL *pBuf = pDose->GetBufferPointer() + (size_t)kd * nPix;
	const CStringA b64 =
		Base64Encode((const unsigned char*)pBuf, nPix * sizeof(VOXEL_REAL));

	// the page draws the CT with its origin dropped to (0,0), so the dose grid is
	//	placed relative to the CT origin to keep the two in the same page frame
	const double offx = dOrg[0] - ctOrg[0];
	const double offy = dOrg[1] - ctOrg[1];

	// isodose levels 0.30..0.95 step 0.05, matching the legacy GDI CPlanarView
	CString levels;
	for (double c = 0.30; c < 1.0; c += 0.05)
	{
		CString t;
		t.Format(_T("%s%.2f"), levels.IsEmpty() ? _T("") : _T(","), c);
		levels += t;
	}

	CString js;
	js.Format(_T("setDose(%d,%d,%.4g,%.4g,%.4g,%.4g,\"%s\",\""),
		nx, ny, dSp[0], dSp[1], offx, offy, (LPCTSTR)levels);
	js += CString(b64);		// ASCII base64 -> wide
	js += _T("\")");
	m_webPlanar.ExecScript(js);
#endif
}

void CBrimstoneView::SetPlanarSliceToIsocenter()
{
#ifdef USE_RTOPT
	CBrimstoneDoc *pDoc = GetDocument();
	if (pDoc == NULL || !pDoc->m_pSeries || !pDoc->m_pPlan)
		return;
	if (pDoc->m_pPlan->GetBeamCount() <= 0)
		return;
	VolumeReal *pCt = pDoc->m_pSeries->GetDensity();
	if (pCt == NULL)
		return;

	const Vector<REAL> vIso = pDoc->m_pPlan->GetBeamAt(0)->GetIsocenter();
	const VolumeReal::PointType ctOrg = pCt->GetOrigin();
	const VolumeReal::SpacingType ctSp = pCt->GetSpacing();
	const int nz = (int)pCt->GetBufferedRegion().GetSize()[2];
	if (nz <= 0 || ctSp[2] == 0.0)
		return;

	int k = (int)floor((vIso[2] - ctOrg[2]) / ctSp[2] + 0.5);
	if (k < 0) k = 0;
	if (k >= nz) k = nz - 1;
	m_planarSliceK = k;
#endif
}

void CBrimstoneView::SendContoursToPlanar()
{
#ifdef USE_RTOPT
	CBrimstoneDoc *pDoc = GetDocument();
	if (pDoc == NULL || !pDoc->m_pSeries)
		return;
	VolumeReal *pCt = pDoc->m_pSeries->GetDensity();
	if (pCt == NULL)
		return;
	const VolumeReal::PointType ctOrg = pCt->GetOrigin();
	const VolumeReal::SpacingType ctSp = pCt->GetSpacing();
	const int nz = (int)pCt->GetBufferedRegion().GetSize()[2];
	if (nz <= 0)
		return;
	if (m_planarSliceK < 0 || m_planarSliceK >= nz)
		m_planarSliceK = nz / 2;
	const double worldZ = ctOrg[2] + (double)m_planarSliceK * ctSp[2];

	// JSON array of {"c":"#rrggbb","p":[[x0,y0,x1,y1,...],...]} -- one entry per
	//	visible structure with contours on this slice, vertices in the page frame
	//	(CT origin dropped to 0,0) so they line up with setSliceF32 / setDose
	CString json = _T("[");
	bool bFirstStruct = true;
	for (int nAt = 0; nAt < pDoc->m_pSeries->GetStructureCount(); nAt++)
	{
		dH::Structure *pStruct = pDoc->m_pSeries->GetStructureAt(nAt);
		if (pStruct == NULL || !pStruct->GetVisible())
			continue;

		CString polys;
		bool bFirstPoly = true;
		for (int nC = 0; nC < pStruct->GetContourCount(); nC++)
		{
			// same slice test as CPlanarView::DrawContours
			if (!IsApproxEqual(pStruct->GetContourRefDist(nC), (REAL)worldZ, (REAL)ctSp[2]))
				continue;
			dH::Structure::PolygonType *pPoly = pStruct->GetContour(nC);
			const int nPts = (int)pPoly->GetNumberOfPoints();
			if (nPts < 2)
				continue;

			CString pts;
			for (int nV = 0; nV < nPts; nV++)
			{
				const auto pos = pPoly->GetPoint(nV)->GetPositionInObjectSpace();
				CString t;
				t.Format(_T("%s%.3f,%.3f"), nV ? _T(",") : _T(""),
					(double)(pos[0] - ctOrg[0]), (double)(pos[1] - ctOrg[1]));
				pts += t;
			}
			polys += bFirstPoly ? _T("[") : _T(",[");
			polys += pts;
			polys += _T("]");
			bFirstPoly = false;
		}
		if (bFirstPoly)
			continue;		// nothing on this slice

		const COLORREF col = pStruct->GetColor();
		CString item;
		item.Format(_T("%s{\"c\":\"#%02x%02x%02x\",\"p\":[%s]}"),
			bFirstStruct ? _T("") : _T(","),
			(unsigned)GetRValue(col), (unsigned)GetGValue(col), (unsigned)GetBValue(col),
			(LPCTSTR)polys);
		json += item;
		bFirstStruct = false;
	}
	json += _T("]");

	m_webPlanar.ExecScript(_T("setContours(") + json + _T(")"));
#endif
}

void CBrimstoneView::OnPlanarMessage(const std::wstring & msg)
{
#ifdef USE_RTOPT
	CString s(msg.c_str());
	CStringArray tok;
	int pos = 0;
	for (CString t = s.Tokenize(_T("|"), pos); !t.IsEmpty(); t = s.Tokenize(_T("|"), pos))
		tok.Add(t);
	if (tok.GetSize() < 1)
		return;

	if (tok[0] == _T("slice") && tok.GetSize() >= 2)
	{
		m_planarSliceK += _wtoi(tok[1]);	// clamped inside SendCtSliceToPlanar
		SendCtSliceToPlanar();
		SendDoseSliceToPlanar();			// keep isodose curves on the new slice
		SendContoursToPlanar();				// ...and the structure contours
	}
	else if (tok[0] == _T("wl") && tok.GetSize() >= 3)
	{
		// vtk colorWindow -> GDI window (see SendCtSliceToPlanar)
		m_wndPlanarView.m_window[0] = (REAL)(_wtof(tok[1]) / 2.0);
		m_wndPlanarView.m_level[0] = (REAL)_wtof(tok[2]);
	}
#endif
}

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneView drawing

/////////////////////////////////////////////////////////////////////////////
void CBrimstoneView::OnDraw(CDC* pDC)
{
	CBrimstoneDoc* pDoc = GetDocument();
	ASSERT_VALID(pDoc);

	CView::OnDraw(pDC);
}

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneView diagnostics

#ifdef _DEBUG
void CBrimstoneView::AssertValid() const
{
	CView::AssertValid();
}

void CBrimstoneView::Dump(CDumpContext& dc) const
{
	CView::Dump(dc);
}

CBrimstoneDoc* CBrimstoneView::GetDocument() // non-debug version is inline
{
	ASSERT(m_pDocument->IsKindOf(RUNTIME_CLASS(CBrimstoneDoc)));
	return (CBrimstoneDoc*)m_pDocument;
}
#endif //_DEBUG

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneView message handlers

/////////////////////////////////////////////////////////////////////////////
int 
	CBrimstoneView::OnCreate(LPCREATESTRUCT lpCreateStruct) 
{
	if (CView::OnCreate(lpCreateStruct) == -1)
		return -1;
	
	// create the planar window
	m_wndPlanarView.Create(NULL, NULL, WS_BORDER | WS_VISIBLE | WS_CHILD | WS_CLIPSIBLINGS, 
		CRect(0, 0, 200, 200), this, /* nID */ 111);

	// load the colormap for dose display
	CDib colormap;
	BOOL bResult = colormap.Load(GetModuleHandle(NULL), IDB_RAINBOW);	
	CSize size = colormap.GetSize();
	m_arrColormap.SetSize(/* size.cx */ size.cy);

	CArray<UCHAR, UCHAR&> arrRaw;
	arrRaw.SetSize(size.cx * size.cy * 3);
	colormap.GetBitmapBits(size.cx * size.cy * 3, arrRaw.GetData());

	int nAtRaw = 0;
	for (int nAt = 0; nAt < m_arrColormap.GetSize(); nAt++)
	{ 
		m_arrColormap[nAt] = RGB(arrRaw[nAtRaw+2], arrRaw[nAtRaw+1], arrRaw[nAtRaw]);
		nAtRaw += (3 * size.cx);
	}

	m_wndPlanarView.SetLUT(m_arrColormap, 1); 

	m_wndPlanarView.SetWindowLevel((REAL) 1.0 / 0.8, 0.4, 1);

	// WebView2 + vtk.js replacement for the GDI planar view. The GDI
	//	m_wndPlanarView stays alive (it still receives Series/dose pointers) but is
	//	hidden beneath the web view; slice pixels are pushed to the page instead.
	//	Set BRIMSTONE_LEGACY_PLANAR=1 to skip the web view and keep the GDI view
	//	visible (side-by-side verification of the vtk.js rendering).
	wchar_t legacyPlanar[8] = { 0 };
	const bool bLegacyPlanar =
		GetEnvironmentVariableW(L"BRIMSTONE_LEGACY_PLANAR", legacyPlanar, 8) > 0
		&& legacyPlanar[0] != L'0';
	if (!bLegacyPlanar)
	{
		m_webPlanar.Create(NULL, NULL, WS_VISIBLE | WS_CHILD | WS_CLIPSIBLINGS,
			CRect(0, 0, 200, 200), this, /* nID */ 117);
		m_webPlanar.SetMessageHandler([this](const std::wstring& m) { OnPlanarMessage(m); });
		NavigateToAsset(m_webPlanar, L"planar");
		m_wndPlanarView.ShowWindow(SW_HIDE);
	}

	// create the graph window
	m_graphDVH.Create(NULL, NULL, WS_BORDER | WS_VISIBLE | WS_CHILD | WS_CLIPSIBLINGS,
		CRect(0, 200, 200, 400), this, /* nID */ 113);

	m_graphDVH.SetLegendLUT(m_arrColormap,
		m_wndPlanarView.m_window[1], m_wndPlanarView.m_level[1]);

	// WebView2 DVH view (chart + Target/OAR/None structure editor) in the same
	//	top-right quadrant. Placeholder geometry; real rect set in OnSize. The
	//	legacy GDI m_graphDVH is hidden -- its CHistogramDataSeries stay attached
	//	so GetDataMatrix() still yields the DVH curves we forward to the page.
	m_webDVH.Create(NULL, NULL, WS_VISIBLE | WS_CHILD | WS_CLIPSIBLINGS,
		CRect(0, 200, 200, 400), this, /* nID */ 116);
	m_webDVH.SetMessageHandler([this](const std::wstring& msg) { OnDvhMessage(msg); });
	NavigateToAsset(m_webDVH, L"dvh");
	m_graphDVH.ShowWindow(SW_HIDE);

	// create the graph window
	m_graphIterations.Create(NULL, NULL, WS_BORDER | WS_VISIBLE | WS_CHILD | WS_CLIPSIBLINGS,
		CRect(0, 200, 200, 400), this, /* nID */ 114);

	for (int nD = 0; nD < dH::Structure::MAX_SCALES; nD++)
		m_pIterDS[nD] = CDataSeries::New();
	m_pIterDS[0]->SetColor(RGB(255, 0, 0));
	m_graphIterations.AddDataSeries(m_pIterDS[0]);
	m_pIterDS[1]->SetColor(RGB(0, 255, 0));
	m_graphIterations.AddDataSeries(m_pIterDS[1]);
	m_pIterDS[2]->SetColor(RGB(0, 0, 255));
	m_graphIterations.AddDataSeries(m_pIterDS[2]);
	m_pIterDS[3]->SetColor(RGB(255, 0, 255));
	m_graphIterations.AddDataSeries(m_pIterDS[3]);

	// WebView2 iteration/convergence chart. Placeholder geometry here; the real
	//	rectangle (bottom-right quadrant) is set in OnSize. It sits
	//	over m_graphIterations, which still receives data.
	m_webChart.Create(NULL, NULL, WS_VISIBLE | WS_CHILD | WS_CLIPSIBLINGS,
		CRect(0, 400, 200, 600), this, /* nID */ 115);
	NavigateToAsset(m_webChart, L"convergence");

	// hide the legacy GDI iteration graph -- the WebView2 chart takes its place.
	//	The data series remain attached to m_graphIterations so the existing
	//	OnOptimizerThreadUpdate flow keeps working (it just paints into a hidden
	//	window) until the chart is wired to receive the data directly.
	m_graphIterations.ShowWindow(SW_HIDE);

	return 0;
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::OnDestroy()
{
	m_pOptThread->PostThreadMessage(WM_QUIT, NULL, NULL);
	CView::OnDestroy();
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::OnInitialUpdate() 
{
	CView::OnInitialUpdate();
	
#ifdef USE_RTOPT
	m_pOptThread->SetPlanOpt(GetDocument()->m_pOptimizer.get());
#endif

	// a different series means that a document was opened, created, or imported
	if (m_wndPlanarView.GetSeries() != GetDocument()->m_pSeries.GetPointer())
	{
		// these still refer to the previous structures
		m_wndPlanarView.SetSelectedStructure(NULL);
		m_wndPlanarView.SetSelectedContour(nullptr);
		m_wndPlanarView.SetSelectedVertex(-1);

		CMainFrame *pFrame = DYNAMIC_DOWNCAST(CMainFrame, GetParentFrame());
		if (pFrame != NULL)
			pFrame->ResetStructures();
	}

	if (GetDocument()->m_pSeries)
	{
		m_wndPlanarView.SetSeries(GetDocument()->m_pSeries);
		//m_wndPlanarView.SetVolume(GetDocument()->m_pSeries->GetDensity(), 0);
		//m_wndPlanarView.m_pSeries = GetDocument()->m_pSeries.get();

	}
	if (GetDocument()->m_pPlan)
	{
		m_wndPlanarView.SetVolume(GetDocument()->m_pPlan->GetDoseMatrix(), 1);
	}
	m_wndPlanarView.Invalidate(TRUE);

	// open the vtk.js planar view on the isocenter's axial plane (not just the
	//	middle slice), then push that CT slice and any current dose isocurves
	SetPlanarSliceToIsocenter();
	SendCtSliceToPlanar();
	SendDoseSliceToPlanar();
	SendContoursToPlanar();

	// set the initial view center
	m_wndPlanarView.InitZoomCenter();
	if (GetDocument()->m_pPlan
		&& GetDocument()->m_pPlan->GetBeamCount() > 0)
	{
		Vector<REAL> vIsocenter = GetDocument()->m_pPlan->GetBeamAt(0)->GetIsocenter();
		m_wndPlanarView.SetCenter(vIsocenter);
	}

	// delete histograms
	m_graphDVH.RemoveAllDataSeries();

	// generate ADDHISTO events
	for (int nAt = 0; nAt < GetDocument()->m_pSeries->GetStructureCount(); nAt++)
	{
		dH::Structure *pStruct = GetDocument()->m_pSeries->GetStructureAt(nAt);
		CHistogram *pHisto = GetDocument()->m_pPlan->GetHistogram(pStruct, false);
		if (NULL != pHisto)
		{
			AddHistogram(pStruct);
		}

#ifdef USE_RTOPT
		// and the target curve, if the prescription was loaded with the plan
		dH::KLDivTerm *pKLDT = dynamic_cast<dH::KLDivTerm*>(
			GetDocument()->m_pOptimizer->GetPrescription(0)->GetStructureTerm(pStruct));
		if (NULL != pKLDT)
		{
			AddTargetCurve(pKLDT);
		}
#endif
	}

	m_graphDVH.Invalidate(TRUE);

	// seed the WebView2 DVH view with the current structures + curves
	SendStructuresToDvh();
	SendDvhCurvesToDvh();
}

/////////////////////////////////////////////////////////////////////////////
void
	CBrimstoneView::OnSize(UINT nType, int cx, int cy) 
{
	CView::OnSize(nType, cx, cy);

	m_wndPlanarView.MoveWindow(0, 0, 5 * cx / 8, cy);

	// vtk.js planar view occupies the same left region, over the GDI planar view
	if (m_webPlanar.GetSafeHwnd() != NULL)
		m_webPlanar.MoveWindow(0, 0, 5 * cx / 8, cy);

	// reposition the graph window
	m_graphDVH.MoveWindow(5 * cx / 8, 0, 3 * cx / 8, cy / 2);

	// WebView2 DVH view occupies the same top-right quadrant, over the GDI graph
	if (m_webDVH.GetSafeHwnd() != NULL)
		m_webDVH.MoveWindow(5 * cx / 8, 0, 3 * cx / 8, cy / 2);

	// reposition the iterations window
	m_graphIterations.MoveWindow(5 * cx / 8, cy / 2, 3 * cx / 8, cy / 2);

	// WebView2 chart occupies the same bottom-right quadrant, over the GDI graph
	if (m_webChart.GetSafeHwnd() != NULL)
		m_webChart.MoveWindow(5 * cx / 8, cy / 2, 3 * cx / 8, cy / 2);
}


static int m_nTotalIter;
static FILE *m_pOutFile = NULL;

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::OnOptimize()
{
	if (!m_bOptimizerRun)
	{
		m_nTotalIter = 0;

		// clear iteration data matrix
		CMatrixNxM<> mEmpty;
		for (int nL = 0; nL < dH::Structure::MAX_SCALES; nL++)
			m_pIterDS[nL]->SetDataMatrix(mEmpty);

		// clear the WebView2 convergence chart
		m_webChart.ExecScript(_T("resetChart()"));

		SetOptimizerRunning(true);
		m_pOptThread->PostThreadMessage(WM_OPTIMIZER_START, 0, 0);
	}
	else
	{
		m_pOptThread->PostThreadMessage(WM_OPTIMIZER_STOP, 0, 0);
	}
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::SetOptimizerRunning(bool bRunning)
	// sets the flags, and stops the prescription being edited meanwhile
{
	m_bOptimizerRun = bRunning;
	GetDocument()->m_bOptimizerRunning = bRunning;

	CMainFrame *pFrame = DYNAMIC_DOWNCAST(CMainFrame, GetParentFrame());
	if (pFrame != NULL)
		pFrame->UpdatePrescriptionControls();

	m_webDVH.ExecScript(bRunning ? _T("setLocked(true)") : _T("setLocked(false)"));
}

/////////////////////////////////////////////////////////////////////////////
void CBrimstoneView::OnUpdateOptimize(CCmdUI *pCmdUI)
{
	pCmdUI->SetCheck(m_bOptimizerRun ? 1 : 0);
}

/////////////////////////////////////////////////////////////////////////////
LRESULT 
	CBrimstoneView::OnOptimizerThreadUpdate(WPARAM wParam, LPARAM lParam)
{
#ifdef USE_RTOPT
	USES_CONVERSION;
	
	const bool bUpdateDisplay = true;
	if (bUpdateDisplay)
	{
		// check if another WM_OPTIMIZER_UPDATE message is waiting
		MSG msg;
		const bool bPeekMessage = false;
		if (bPeekMessage
			&& ::PeekMessage(&msg, (HWND) INVALID_HANDLE_VALUE, WM_OPTIMIZER_UPDATE, WM_OPTIMIZER_UPDATE, PM_REMOVE))
		{
			// if so, skip processing this one
			return 0;
		}

		COptThread::COptIterData *pOID = (COptThread::COptIterData *) lParam;
		ASSERT(pOID != NULL);

		// Plot the KL data-fit term, not F: with the entropy regularizer
		//	F = KL - w*H goes negative once KL is small (all of level 0 in the
		//	knee runs), and a -log10(F) chart silently dropped those iterations,
		//	making the finer levels look as if they never ran. KL is >= 0 by
		//	construction; F is sent alongside for the chart's readout.
		if (pOID->m_kl > 0.0)
		{
			const double yVal = log10(pOID->m_kl);
			m_pIterDS[pOID->m_nLevel]->AddDataPoint(MakeVector<2>(m_nTotalIter, yVal));

			// feed the same point to the WebView2 convergence chart
			CString strJs;
			strJs.Format(_T("addPoint(%d,%d,%.6g,%.6g,%.6g)"), pOID->m_nLevel, m_nTotalIter,
				yVal, (double) pOID->m_ofvalue, (double) pOID->m_kl);
			m_webChart.ExecScript(strJs);
		}

		const int nUpdateEvery = 1;
		if (m_nTotalIter % nUpdateEvery == 0)
		{
			GetDocument()->m_pOptimizer->SetStateVectorToPlan(pOID->m_vParam);
			SendDvhCurvesToDvh();
		}
		m_nTotalIter++;

		RedrawWindow(NULL, NULL, RDW_INVALIDATE | RDW_UPDATENOW);
	}
#endif

	return 0;
}

/////////////////////////////////////////////////////////////////////////////
LRESULT 
	CBrimstoneView::OnOptimizerThreadDone(WPARAM wParam, LPARAM lParam)
{
#ifdef USE_RTOPT
	COptThread::COptIterData *pOID = (COptThread::COptIterData *) lParam;
	if (pOID != NULL)
	{
		GetDocument()->m_pOptimizer->SetStateVectorToPlan(pOID->m_vParam);
		GetDocument()->SetModifiedFlag(TRUE);
		SendDvhCurvesToDvh();
		SendDoseSliceToPlanar();		// refresh isodose curves with the final dose
		RedrawWindow(NULL, NULL, RDW_INVALIDATE | RDW_UPDATENOW);
	}

	SetOptimizerRunning(false);

	// Sweep instrumentation: when BRIMSTONE_OBJECTIVE_FILE is set (e.g. by the
	//	isocenter-sweep driver), write the final level-0 objective value to that
	//	file. The file's appearance also serves as the optimizer-done signal, so
	//	the driver can wait on a result instead of sleeping a fixed interval.
	//	Inert for normal interactive runs where the env var is unset.
	char szObjFile[MAX_PATH] = {0};
	if (GetEnvironmentVariableA("BRIMSTONE_OBJECTIVE_FILE", szObjFile, MAX_PATH) > 0)
	{
		dH::PlanOptimizer *pOpt = GetDocument()->m_pOptimizer.get();
		if (pOpt != NULL)
		{
			// level-0 (finest) values. The optimizer minimizes F = KL - w*H
			//	(softmax entropy), so GetFinalValue() is F; the prescription
			//	caches the KL and entropy split from its last evaluation.
			const REAL freeEnergy = pOpt->GetOptimizer(0)->GetFinalValue();
			dH::Prescription *pPresc0 = pOpt->GetPrescription(0);
			const REAL kl = pPresc0->GetLastKL();
			const REAL entropy = pPresc0->GetLastEntropy();
			FILE *fp = NULL;
			if (fopen_s(&fp, szObjFile, "w") == 0 && fp != NULL)
			{
				fprintf(fp, "free_energy=%.10g kl=%.10g entropy=%.10g\n",
					(double) freeEnergy, (double) kl, (double) entropy);
				fclose(fp);
			}
		}
	}
#endif

	return 0;
}

/////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::ScanBeamlets(int nLevel)
{
	dH::Plan::Pointer pPlan = GetDocument()->m_pPlan;

	if (nLevel == 0)
	{
		for (int nAt = pPlan->GetBeamAt(0)->GetBeamletCount()-1; 
			nAt >= // 0; // 
				pPlan->GetBeamAt(0)->GetBeamletCount()/2; 
			nAt--)
		{
			CVectorN<> vWeights;
			vWeights.SetDim(pPlan->GetBeamAt(0)->GetBeamletCount());
			vWeights.SetZero();
			vWeights[nAt] = (REAL) 0.8;

			for (int nAtBeam = 0; nAtBeam < pPlan->GetBeamCount(); nAtBeam++)
			{
				CBeam *pBeam = pPlan->GetBeamAt(nAtBeam);
				pBeam->SetIntensityMap(vWeights);
			}
			//CVolume<VOXEL_REAL> *pDose = 
			pPlan->GetDoseMatrix();		// triggers recalc
			//VOXEL_REAL maxDose = pDose->GetMax();
			//TRACE("maxDose = %f\n", maxDose);

			m_wndPlanarView.RedrawWindow(NULL, NULL, RDW_INVALIDATE | RDW_ERASE | RDW_UPDATENOW);
		}	
	}
	//else
	//{
	//	for (int nAtBeam = 0; nAtBeam < pPlan->GetBeamCount(); nAtBeam++)
	//	{
	//		CBeam *pBeam = pPlan->GetBeamAt(nAtBeam);
	//		for (int nShift = -pBeam->GetBeamletCount(nLevel) / 2; 
	//				nShift<= pBeam->GetBeamletCount(nLevel) / 2; nShift++)
	//		{
	//			CVolume<VOXEL_REAL> *pBeamlet = pBeam->GetBeamlet(nShift);
	//			m_wndPlanarView.SetVolume(pBeamlet, 1);
	//			m_wndPlanarView.RedrawWindow(NULL, NULL, RDW_INVALIDATE | RDW_ERASE | RDW_UPDATENOW);
	//		}

	//	}	
	//}
}

////////////////////////////////////////////////////////////////////////////
void 
	CBrimstoneView::OnViewScanbeamlets()
{
	ScanBeamlets(0);

}
