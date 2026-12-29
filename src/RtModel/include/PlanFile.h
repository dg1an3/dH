// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
//
// PlanFile.h: saves / loads a complete plan (CT density, structures and
//	contours, beams, beamlets, beamlet weights, and prescription) as a single
//	self-contained binary stream.
//
#pragma once

#include <iosfwd>
#include <memory>

#include <PlanOptimizer.h>

namespace dH
{

// current version of the format -- bump whenever the layout changes
const unsigned int PLAN_FILE_VERSION = 1;

// Writes the plan, its series, and the prescription's terms. The stream must
//	have been opened in binary mode. Throws std::runtime_error on failure.
void SavePlan(std::ostream& os, Plan *pPlan, Prescription *pPresc);

// A plan as read by LoadPlan. The pointers refer to one another, so they need
//	to be kept (and replaced) together.
struct LoadedPlan
{
	Series::Pointer m_pSeries;
	Plan::Pointer m_pPlan;
	std::unique_ptr<PlanOptimizer> m_pOptimizer;
};

// Reads a plan in to newly-created objects, so a file that turns out to be
//	damaged can't leave the caller's current plan half-replaced. The stream must
//	be seekable, and opened in binary mode. Throws std::runtime_error if the
//	stream isn't a readable plan.
void LoadPlan(std::istream& is, LoadedPlan& loaded);

}	// namespace dH
