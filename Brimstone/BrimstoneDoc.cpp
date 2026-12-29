// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: BrimstoneDoc.cpp 650 2009-11-05 22:24:55Z dglane001 $
#include "stdafx.h"

#include <fstream>
#include <stdexcept>

#include "Brimstone.h"

#include "BrimstoneDoc.h"

#ifdef USE_RTOPT
#include <Prescription.h>
#endif
#include <PlanFile.h>

#include <BeamDoseCalc.h>

#include "SeriesDicomImporter.h"
#include "PlanSetupDlg.h"

#ifdef _DEBUG
#define new DEBUG_NEW
#undef THIS_FILE
static char THIS_FILE[] = __FILE__;
#endif

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneDoc

IMPLEMENT_DYNCREATE(CBrimstoneDoc, CDocument)

BEGIN_MESSAGE_MAP(CBrimstoneDoc, CDocument)
	//{{AFX_MSG_MAP(CBrimstoneDoc)
	ON_COMMAND(ID_GENBEAMLETS, OnGenbeamlets)
	ON_COMMAND(ID_FILE_IMPORT_DCM, OnFileImportDcm)
	//}}AFX_MSG_MAP
	ON_COMMAND_EX(ID_FILE_NEW, &CBrimstoneDoc::OnFileNew)
END_MESSAGE_MAP()

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneDoc construction/destruction

/////////////////////////////////////////////////////////////////////////////
CBrimstoneDoc::CBrimstoneDoc()
	: m_bOptimizerRunning(false)
{
	// ensure delete of document on close
	m_bAutoDelete = TRUE;
}

/////////////////////////////////////////////////////////////////////////////
CBrimstoneDoc::~CBrimstoneDoc()
{
}

/////////////////////////////////////////////////////////////////////////////
void CBrimstoneDoc::DeleteContents() 
{
#ifdef USE_RTOPT
	// the optimizer refers to the plan, so has to go first
	m_pOptimizer.reset();
#endif

	// create series * plan
	m_pSeries = dH::Series::New();
	m_pPlan = dH::Plan::New();
	m_pPlan->SetSeries(m_pSeries);

#ifdef USE_RTOPT
	m_pOptimizer.reset(new dH::PlanOptimizer(m_pPlan));
#endif

	CDocument::DeleteContents();
}

/////////////////////////////////////////////////////////////////////////////
// CBrimstoneDoc diagnostics

#ifdef _DEBUG
void CBrimstoneDoc::AssertValid() const
{
	CDocument::AssertValid();
}

void CBrimstoneDoc::Dump(CDumpContext& dc) const
{
	CDocument::Dump(dc);
}
#endif //_DEBUG

/////////////////////////////////////////////////////////////////////////////
bool CBrimstoneDoc::CheckOptimizerStopped()
	// the optimizer thread uses the plan, so it can't be saved or replaced meanwhile
{
	if (m_bOptimizerRunning)
		AfxMessageBox(_T("Please stop the optimizer first."));
	return !m_bOptimizerRunning;
}

/////////////////////////////////////////////////////////////////////////////
BOOL CBrimstoneDoc::OnOpenDocument(LPCTSTR lpszPathName) 
{
	if (!CheckOptimizerStopped())
		return FALSE;

	// read in to separate objects, so that the current plan is left alone (as is
	//	the document's modified flag, which MFC checks for) if there's a problem
	CWaitCursor wait;
	dH::LoadedPlan loaded;
	try
	{
		std::ifstream is(lpszPathName, std::ios::in | std::ios::binary);
		if (!is)
			throw std::runtime_error("The file could not be opened.");
		dH::LoadPlan(is, loaded);

		// form the dose now, rather than on first display
		if (loaded.m_pPlan->GetBeamCount() > 0)
			loaded.m_pPlan->GetDoseMatrix();
	}
	catch (const std::exception& e)
	{
		AfxMessageBox(CString(_T("Unable to open the plan.\n\n")) + CString(e.what()));
		return FALSE;
	}
	catch (CException *pEx)
	{
		// MFC's operator new throws one of these when out of memory
		pEx->ReportError();
		pEx->Delete();
		return FALSE;
	}

	DeleteContents();
	m_pOptimizer = std::move(loaded.m_pOptimizer);
	m_pPlan = loaded.m_pPlan;
	m_pSeries = loaded.m_pSeries;

	SetModifiedFlag(FALSE);
	return TRUE;
}

/////////////////////////////////////////////////////////////////////////////
BOOL CBrimstoneDoc::OnSaveDocument(LPCTSTR lpszPathName)
{
	if (!CheckOptimizerStopped())
		return FALSE;

	// write to a temporary file first, so that a failure part-way through can't
	//	destroy the previously-saved plan
	CWaitCursor wait;
	const CString strTempName = CString(lpszPathName) + _T(".tmp");
	CString strError;
	try
	{
		std::ofstream os((LPCTSTR) strTempName,
			std::ios::out | std::ios::binary | std::ios::trunc);
		if (!os)
			throw std::runtime_error("The file could not be created.");
		dH::SavePlan(os, m_pPlan, m_pOptimizer->GetPrescription(0));
		os.close();
		if (!os)
			throw std::runtime_error("The plan could not be written. The disk may be full.");
		if (!::MoveFileEx(strTempName, lpszPathName, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
			throw std::runtime_error("The existing file could not be replaced.");
	}
	catch (const std::exception& e)
	{
		strError = e.what();
	}

	if (!strError.IsEmpty())
	{
		::DeleteFile(strTempName);
		AfxMessageBox(_T("Unable to save the plan.\n\n") + strError);
		return FALSE;
	}

	SetModifiedFlag(FALSE);
	return TRUE;
}

/////////////////////////////////////////////////////////////////////////////
BOOL CBrimstoneDoc::OnFileNew(UINT nID)
	// returns TRUE if the command has been dealt with, or else the application
	//	handles it. (OnNewDocument would be too late: MFC has already offered to
	//	save the plan and reset the title by then.)
{
	return !CheckOptimizerStopped();
}

/////////////////////////////////////////////////////////////////////////////
void CBrimstoneDoc::OnGenbeamlets() 
{
	if (!CheckOptimizerStopped())
		return;

	// DON'T delete existing plan, as this will require resetting the PlanarView
	/// m_pPlan.reset(new CPlan());

	// set up a new optimizer
#ifdef USE_RTOPT
	m_pOptimizer.reset(new dH::PlanOptimizer(m_pPlan));
#endif

	CPlanSetupDlg dlgSetup(m_pOptimizer->GetPyramid(), AfxGetMainWnd());
	if (dlgSetup.DoModal() == IDOK)
	{

	}
	VolumeReal *pVR = m_pPlan->GetBeamAt(0)->GetBeamlet(0);
	VOXEL_REAL max;
	VoxelMax<VOXEL_REAL>(&max, pVR->GetBufferPointer(),
		pVR->GetBufferedRegion().GetSize()[0],
		pVR->GetBufferedRegion().GetSize());

	// the intensity map has to be sized to the beam's level 0 beamlet count.
	//	CBeam::SetIntensityMap sizes the map buffer, but leaves m_arrBeamlets
	//	(and so GetBeamletCount) alone; the two are then read independently
	//	downstream -- PlanOptimizer::InvFilterStateVector ConformTo's its
	//	output buffer to the map, while PlanPyramid::InvFiltIntensityMap
	//	drives its write extent from GetBeamletCount. Sizing the map to a
	//	fixed 1 left them disagreeing 1-vs-39, overrunning that buffer by 38
	//	elements on every CG iteration, and made CBeam::GetDoseMatrix's
	//	size == m_arrBeamlets.size() guard silently skip the dose calc.
	for (int nAtBeam = 0; nAtBeam < m_pPlan->GetBeamCount(); nAtBeam++)
	{
		CBeam *pBeam = m_pPlan->GetBeamAt(nAtBeam);
		const int nBeamletCount = pBeam->GetBeamletCount();
		if (nBeamletCount == 0)
			continue;

		// NOTE: SetDim zeroes the newly-added elements, so only the center
		//		beamlet needs to be set
		CVectorN<> vWeights;
		vWeights.SetDim(nBeamletCount);
		vWeights[nBeamletCount / 2] = 0.99; // 70.0;
		pBeam->SetIntensityMap(vWeights);
	}
	m_pPlan->GetDoseMatrix();
	SetModifiedFlag(TRUE);

	// this is used to prime CBrimstoneView's optimizer thread
	SendInitialUpdate();
}

/////////////////////////////////////////////////////////////////////////////
void CBrimstoneDoc::OnFileImportDcm() 
{
	if (!CheckOptimizerStopped())
		return;

	// remove existing data
	if (!SaveModified())
		return;

	CFileDialog dlg(TRUE, NULL, NULL, OFN_ALLOWMULTISELECT | OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR);
	CString strFilenames;
	dlg.m_ofn.lpstrFile = strFilenames.GetBuffer(16384);
	dlg.m_ofn.nMaxFile = 16384;
	if (dlg.DoModal() == IDOK)
	{
		// shut it down
		DeleteContents();

		// update views for new document objects
		//SendInitialUpdate();

		// construct the importer
		CSeriesDicomImporter dcmImp(m_pSeries, &dlg);

		// process files
		int nCount = 0;
		do
		{
			nCount = dcmImp.ProcessNext();
			TRACE("Processing %i\n", nCount);
		} while (nCount > 0);

#define PATCH_HOLE
#ifdef PATCH_HOLE
		// now patch the hole
		VolumeReal::IndexType idx;
		for (idx[2] = 0; idx[2] < m_pSeries->GetDensity()->GetBufferedRegion().GetSize()[2]; idx[2]++)
		{
			for (idx[1] = 97; idx[1] < 107; idx[1]++)
			{
				for (idx[0] = 109; idx[0] < 126; idx[0]++)
				{
					VOXEL_REAL value = 25.0 - 50.0 * (VOXEL_REAL) rand() / (VOXEL_REAL) RAND_MAX;
					m_pSeries->GetDensity()->SetPixel(idx, value);
					// (*m_pSeries->m_pDens)[nZ][nY][nX] = 25.0 - 50.0 * (VOXEL_REAL) rand() / (VOXEL_REAL) RAND_MAX;
				}
			}
		}
#endif

		if (this->m_pSeries->GetStructureCount() > 0)
		{
			dH::Structure *pStruct = this->m_pSeries->GetStructureAt(0);
			CString strName(pStruct->GetName().c_str());
			//pStruct->CalcRegion();
		}

		// TODO: update the viewer with the correct plane isocenter position

		// set path name
		// SetPathName("");

		SetModifiedFlag(TRUE);

		// update views for new document objects
		SendInitialUpdate();
	}
}
