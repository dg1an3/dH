// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: BrimstoneView.h 640 2009-06-13 05:06:50Z dglane001 $
#if !defined(AFX_BRIMSTONEVIEW_H__315F9461_92CF_4D86_B8C6_304D8C253E91__INCLUDED_)
#define AFX_BRIMSTONEVIEW_H__315F9461_92CF_4D86_B8C6_304D8C253E91__INCLUDED_

#include <Graph.h>
#include "PlanarView.h"	// Added by ClassView
#include "OptThread.h"
#include "WebView2Host.h"

#if _MSC_VER > 1000
#pragma once
#endif // _MSC_VER > 1000

namespace dH
{
	class VOITerm;
}

//////////////////////////////////////////////////////////////////////
// class CBrimstoneView
//
// manages the view of the plan data
//////////////////////////////////////////////////////////////////////
class CBrimstoneView : public CView
{
protected: // create from serialization only
	CBrimstoneView();
	DECLARE_DYNCREATE(CBrimstoneView)

// Attributes
public:
	CBrimstoneDoc* GetDocument();

	// planar view of images / contours / dose
	CPlanarView m_wndPlanarView;

	// colormap for the dose display
	CArray<COLORREF, COLORREF> m_arrColormap;

	// graph to display the histogram
	CGraph m_graphDVH;

	// graph to display iterations
	CGraph m_graphIterations;
	CDataSeries::Pointer m_dsIter;

	// WebView2-hosted replacement for the iteration/convergence graph
	CWebView2Host m_webChart;

	// WebView2-hosted DVH view: DVH chart + the Target/OAR/None structure editor
	CWebView2Host m_webDVH;

	// WebView2 + vtk.js replacement for the GDI planar (CT/dose/contour) view
	CWebView2Host m_webPlanar;

	// current axial slice index fed to the vtk.js planar view
	int m_planarSliceK;

	// stores data series for iteration graph
	CDataSeries::Pointer m_pIterDS[dH::Structure::MAX_SCALES];

	// generates a histogram for the specified structure
	void AddHistogram(dH::Structure * pStruct);
	void RemoveHistogram(dH::Structure * pStruct);

	// called when a structure's contours have been edited
	void OnContoursChanged(dH::Structure * pStruct);

	// called when the structures' regions have changed (contours or priority)
	void OnRegionsChanged();

	// add new structure term
	void AddStructTerm(dH::VOITerm * pVOIT);

	// adds the target curve for a term that is already part of the prescription
	void AddTargetCurve(dH::KLDivTerm * pKLDT);

	// WebView2 DVH view: push structure list + DVH curves to the page, and
	//	handle edits (type/interval/weight/color/order) posted back from it
	void SendStructuresToDvh();
	void SendDvhCurvesToDvh();
	void UpdateDvhView();		// both of these
	void OnDvhMessage(const std::wstring & msg);

	// WebView2 + vtk.js planar view: push the current axial CT slice to the page
	//	and handle interaction (slice scroll / window-level) posted back from it
	void SendCtSliceToPlanar();
	// push the dose slice (at the same world-z as the CT slice) so the page can
	//	draw isodose curves over the CT
	void SendDoseSliceToPlanar();
	// set m_planarSliceK to the CT slice containing the beam isocenter's z-plane
	void SetPlanarSliceToIsocenter();
	void OnPlanarMessage(const std::wstring & msg);
	// push the visible structures' contours on the current slice so the page
	//	can draw them over the CT (also called by the prescription toolbar when
	//	a structure's visibility is toggled)
	void SendContoursToPlanar();

// Operations
public:

	// scans the beamlets for the given level
	void ScanBeamlets(int nLevel);

// Overrides
	// ClassWizard generated virtual function overrides
	//{{AFX_VIRTUAL(CBrimstoneView)
	public:
	virtual void OnDraw(CDC* pDC);  // overridden to draw this view
	virtual BOOL PreCreateWindow(CREATESTRUCT& cs);
	virtual void OnInitialUpdate();
	protected:
	//}}AFX_VIRTUAL

// Implementation
public:
	virtual ~CBrimstoneView();
#ifdef _DEBUG
	virtual void AssertValid() const;
	virtual void Dump(CDumpContext& dc) const;
#endif

protected:
	// my optimizer thread pointer
	COptThread *m_pOptThread;

	// flag when optimizer should continue running
	bool m_bOptimizerRun;

	// sets the flags, and stops the prescription being edited meanwhile
	void SetOptimizerRunning(bool bRunning);

// Generated message map functions
public:
	//{{AFX_MSG(CBrimstoneView)
	afx_msg int OnCreate(LPCREATESTRUCT lpCreateStruct);
	afx_msg void OnDestroy();
	afx_msg void OnSize(UINT nType, int cx, int cy);
	afx_msg void OnOptimize();
	afx_msg void OnUpdateOptimize(CCmdUI *pCmdUI);
	// custom handlers for optimizer thread messages
	afx_msg LRESULT OnOptimizerThreadUpdate(WPARAM wParam, LPARAM lParam);
	afx_msg LRESULT OnOptimizerThreadDone(WPARAM wParam, LPARAM lParam);
	//}}AFX_MSG
	DECLARE_MESSAGE_MAP()
	afx_msg void OnViewScanbeamlets();
};

#ifndef _DEBUG  // debug version in BrimstoneView.cpp
inline CBrimstoneDoc* CBrimstoneView::GetDocument()
   { return (CBrimstoneDoc*)m_pDocument; }
#endif

/////////////////////////////////////////////////////////////////////////////

//{{AFX_INSERT_LOCATION}}
// Microsoft Visual C++ will insert additional declarations immediately before the previous line.

#endif // !defined(AFX_BRIMSTONEVIEW_H__315F9461_92CF_4D86_B8C6_304D8C253E91__INCLUDED_)
