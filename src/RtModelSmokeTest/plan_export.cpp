// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
//
// plan_export: writes the optimization problem of a saved plan as .npy arrays,
// for python/pybrimstone/torch_opt.py.
//
//   plan_export <plan.brim | --phantom> <output folder> [--optimize]
//
// For each pyramid level N, in <output folder>/levelN:
//   influence.npy     beamlet dose [voxel, beamlet], only for voxels that are in
//                     a structure with a prescription (no others matter to the
//                     objective)
//   voxels.npy        index of each of those voxels in the dose grid
//   regions.npy       structure mask [term, voxel]
//   target.npy        convolved target histogram [term, bin]
//   kernel_min/max    histogram kernels
//   adaptive_var.npy  adaptive variance per beamlet, as it is when a level starts
//   ref_x/f/grad.npy  two test points [point, beamlet], with the C++ objective
//                     and gradient there: a low dose, and an uneven high one
//   level.json        the scalar parameters
//
// In <output folder>/beamlets, for python/pybrimstone/torch_dose.py, the slice
// through the isocentre of the first beam's dose grid (x is along the beam):
//   density.npy       [y, x]
//   dose.npy          of each finest-level beamlet [beamlet, y, x]
//   beamlets.json     the grid's spacing, and the isocentre in voxels
//
// --optimize also runs the C++ optimizer, and writes its result to
//   cpp_weights.npy (finest-level beamlet weights) and cpp_result.json

#include "stdafx.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "PlanFile.h"
#include "SigmoidParams.h"
#include "phantom_plan.h"

namespace fs = std::filesystem;

namespace {

// the variance range that Prescription applies has no accessor
struct VarRange : dH::Prescription
{
    static double lower(const dH::Prescription& p) { return p.*(&VarRange::m_varMin); }
    static double upper(const dH::Prescription& p) { return p.*(&VarRange::m_varMax); }
};

template <class T> const char* dtype();
template <> const char* dtype<float>() { return "<f4"; }
template <> const char* dtype<double>() { return "<f8"; }
template <> const char* dtype<std::int64_t>() { return "<i8"; }

// version 1.0 of numpy's file format
template <class T>
void saveNpy(const fs::path& path, const std::vector<T>& data, const std::vector<size_t>& shape)
{
    std::string dims;
    size_t count = 1;
    for (size_t n : shape)
    {
        dims += std::to_string(n) + ",";
        count *= n;
    }
    if (count != data.size())
        throw std::runtime_error("wrong size for " + path.string());

    std::string header = std::string("{'descr': '") + dtype<T>()
        + "', 'fortran_order': False, 'shape': (" + dims + "), }";
    header.resize((header.size() + 11 + 63) / 64 * 64 - 11, ' ');
    header += '\n';

    std::ofstream os(path, std::ios::binary);
    os.write("\x93NUMPY\x01\x00", 8);
    const char length[2] = {(char) (header.size() & 0xff), (char) (header.size() >> 8)};
    os.write(length, 2);
    os.write(header.data(), header.size());
    os.write(reinterpret_cast<const char*>(data.data()), data.size() * sizeof(T));
    if (!os)
        throw std::runtime_error("cannot write " + path.string());
}

std::vector<double> toStd(const CVectorN<>& v)
{
    std::vector<double> out(v.GetDim());
    for (int i = 0; i < v.GetDim(); ++i)
        out[i] = v[i];
    return out;
}

std::string quoted(const std::string& s)
{
    std::string out = "\"";
    for (char c : s)
    {
        if (c == '"' || c == '\\')
            out += '\\';
        out += ((unsigned char) c < 0x20) ? ' ' : c;
    }
    return out + "\"";
}

double secondsSince(std::chrono::steady_clock::time_point start)
{
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

bool sameGrid(const VolumeReal* a, const VolumeReal* b)
{
    return a->GetBufferedRegion() == b->GetBufferedRegion()
        && a->GetSpacing() == b->GetSpacing() && a->GetOrigin() == b->GetOrigin()
        && a->GetDirection() == b->GetDirection();
}

// a beamlet on the grid of the objective's dose. Prescription resamples the sum
// of each beam's beamlets: that is linear, so each can be resampled instead.
VolumeReal::ConstPointer onGrid(VolumeReal* beamlet, VolumeReal* grid)
{
    if (sameGrid(beamlet, grid))
        return beamlet;
    // the filter's defaults are an identity transform and linear interpolation
    auto resampler = itk::ResampleImageFilter<VolumeReal, VolumeReal, REAL>::New();
    resampler->SetInput(beamlet);
    resampler->SetOutputParametersFromImage(grid);
    resampler->Update();
    return resampler->GetOutput();
}

void exportLevel(dH::PlanOptimizer& optimizer, int level, const fs::path& dir)
{
    fs::create_directories(dir);
    dH::Prescription& presc = *optimizer.GetPrescription(level);
    dH::Plan* plan = optimizer.GetPyramid()->GetPlan(level);
    const int beamlets = plan->GetTotalBeamletCount();
    presc.UpdateHistogramRegions();
    optimizer.GetOptimizer(level)->PrepareAdaptiveVariance(beamlets);

    // evaluate the reference first: this also brings the histograms up to date
    std::vector<double> refX, refF, refGrad;
    double seconds = 0.0;
    for (int point = 0; point < 2; ++point)
    {
        CVectorN<> x, grad;
        x.SetDim(beamlets);
        for (int i = 0; i < beamlets; ++i)
            x[i] = point == 0 ? -3.0 + 0.5 * std::sin(1.7 * i) : 4.0 * std::sin(1.7 * i);
        const auto start = std::chrono::steady_clock::now();
        refF.push_back(presc(x, &grad));
        seconds = secondsSince(start);
        for (int i = 0; i < beamlets; ++i)
        {
            refX.push_back(x[i]);
            refGrad.push_back(grad[i]);
        }
    }
    saveNpy(dir / "ref_x.npy", refX, {2, (size_t) beamlets});
    saveNpy(dir / "ref_grad.npy", refGrad, {2, (size_t) beamlets});
    saveNpy(dir / "ref_f.npy", refF, {2});

    std::vector<dH::VOITerm*> terms;
    for (auto& entry : presc.m_mapVOITs)
        if (entry.second->GetWeight() >= DEFAULT_EPSILON)
            terms.push_back(entry.second);
    if (terms.empty())
        throw std::runtime_error("the plan has no prescription");

    // voxels in any of the regions
    const size_t gridSize = presc.m_sumVolume->GetBufferedRegion().GetNumberOfPixels();
    std::vector<std::int64_t> voxels;
    for (size_t v = 0; v < gridSize; ++v)
        for (dH::VOITerm* term : terms)
            if (term->GetHistogram()->GetRegion()->GetBufferPointer()[v] > 0.0f)
            {
                voxels.push_back((std::int64_t) v);
                break;
            }
    saveNpy(dir / "voxels.npy", voxels, {voxels.size()});

    std::vector<float> influence(voxels.size() * beamlets);
    for (int i = 0; i < beamlets; ++i)
    {
        int beam, shift;
        presc.GetBeamletFromSVElem(i, &beam, &shift);
        const VolumeReal::ConstPointer dose =
            onGrid(plan->GetBeamAt(beam)->GetBeamlet(shift), presc.m_sumVolume);
        for (size_t v = 0; v < voxels.size(); ++v)
            influence[v * beamlets + i] = dose->GetBufferPointer()[voxels[v]];
    }
    saveNpy(dir / "influence.npy", influence, {voxels.size(), (size_t) beamlets});

    std::vector<float> regions;
    std::vector<double> targets;
    std::string names, types, weights;
    size_t targetBins = 0;
    for (dH::VOITerm* term : terms)
        targetBins = (std::max)(targetBins,
            (size_t) static_cast<dH::KLDivTerm*>(term)->GetTargetGBins().GetDim());
    for (dH::VOITerm* term : terms)
    {
        const float* region = term->GetHistogram()->GetRegion()->GetBufferPointer();
        for (std::int64_t v : voxels)
            regions.push_back(region[v]);
        std::vector<double> target = toStd(static_cast<dH::KLDivTerm*>(term)->GetTargetGBins());
        target.resize(targetBins, 0.0);
        targets.insert(targets.end(), target.begin(), target.end());

        std::ostringstream weight;
        weight << std::setprecision(17) << term->GetWeight();
        const std::string sep = names.empty() ? "" : ", ";
        names += sep + quoted(term->GetVOI()->GetName());
        types += sep + std::to_string((int) term->GetVOI()->GetType());
        weights += sep + weight.str();
    }
    saveNpy(dir / "regions.npy", regions, {terms.size(), voxels.size()});
    saveNpy(dir / "target.npy", targets, {terms.size(), targetBins});

    const CHistogram& histogram = *terms[0]->GetHistogram();
    const std::vector<double> kernelMin = toStd(histogram.GetKernelVarMin());
    const std::vector<double> kernelMax = toStd(histogram.GetKernelVarMax());
    saveNpy(dir / "kernel_min.npy", kernelMin, {kernelMin.size()});
    saveNpy(dir / "kernel_max.npy", kernelMax, {kernelMax.size()});
    saveNpy(dir / "adaptive_var.npy",
        toStd(optimizer.GetOptimizer(level)->GetAdaptiveVariance()), {(size_t) beamlets});

    std::ofstream json(dir / "level.json");
    json << std::setprecision(17) << "{\n"
        << "  \"beams\": " << plan->GetBeamCount() << ",\n"
        << "  \"names\": [" << names << "],\n"
        << "  \"types\": [" << types << "],\n"
        << "  \"weights\": [" << weights << "],\n"
        << "  \"grid_voxels\": " << gridSize << ",\n"
        << "  \"bin_min\": " << histogram.GetBinMinValue() << ",\n"
        << "  \"bin_width\": " << histogram.GetBinWidth() << ",\n"
        << "  \"var_min\": " << VarRange::lower(presc) << ",\n"
        << "  \"var_max\": " << VarRange::upper(presc) << ",\n"
        << "  \"slope_variance\": " << (presc.GetTransformSlopeVariance() ? "true" : "false") << ",\n"
        << "  \"input_scale\": " << presc.m_inputScale << ",\n"
        << "  \"max_weight\": " << dH::GetSigmoidScale() << ",\n"
        << "  \"entropy_weight\": " << presc.GetEntropyWeight() << ",\n"
        << "  \"entropy_separable\": " << (presc.GetEntropySeparable() ? "true" : "false") << ",\n"
        << "  \"cpp_gradient_ms\": " << 1e3 * seconds << "\n}\n";
    if (!json)
        throw std::runtime_error("cannot write level.json");

    std::printf("level %d: %d beamlets, %zu of %zu voxels, F %.8g and %.8g, "
        "%.0f ms per gradient\n",
        level, beamlets, voxels.size(), gridSize, refF[0], refF[1], 1e3 * seconds);
}

void exportBeamlets(dH::Plan* plan, const fs::path& dir)
{
    fs::create_directories(dir);
    CBeam* beam = plan->GetBeamAt(0);
    const int count = beam->GetBeamletCount();
    VolumeReal* grid = beam->GetBeamlet(0);
    const VolumeReal::SizeType size = grid->GetBufferedRegion().GetSize();

    VolumeReal::PointType isocentre;
    for (int d = 0; d < 3; ++d)
        isocentre[d] = beam->GetIsocenter()[d];
    const auto centre =
        grid->TransformPhysicalPointToContinuousIndex<double, VolumeReal::PointValueType>(isocentre);
    const size_t area = size[0] * size[1];
    const size_t start = area * (size_t) std::lround(centre[2]);
    if (start >= area * size[2])
        throw std::runtime_error("the isocentre is outside the dose grid");

    const VolumeReal::ConstPointer density = onGrid(plan->GetMassDensity(), grid);
    const float* first = density->GetBufferPointer() + start;
    saveNpy(dir / "density.npy", std::vector<float>(first, first + area), {size[1], size[0]});

    std::vector<float> dose;
    for (int shift = -(count / 2); shift <= count / 2; ++shift)
    {
        first = beam->GetBeamlet(shift)->GetBufferPointer() + start;
        dose.insert(dose.end(), first, first + area);
    }
    saveNpy(dir / "dose.npy", dose, {(size_t) count, size[1], size[0]});

    std::ofstream json(dir / "beamlets.json");
    json << std::setprecision(17) << "{\"spacing\": " << grid->GetSpacing()[0]
        << ", \"isocentre\": [" << centre[0] << ", " << centre[1] << "]}\n";
    if (!json)
        throw std::runtime_error("cannot write beamlets.json");
}

BOOL countIteration(DynamicCovarianceOptimizer*, void* count)
{
    ++*static_cast<int*>(count);
    return TRUE;
}

void runOptimizer(dH::PlanOptimizer& optimizer, const fs::path& dir)
{
    int iterations = 0;
    CVectorN<> weights;
    const auto start = std::chrono::steady_clock::now();
    if (!optimizer.Optimize(weights, countIteration, &iterations))
        throw std::runtime_error("the optimization failed");
    const double seconds = secondsSince(start);
    saveNpy(dir / "cpp_weights.npy", toStd(weights), {(size_t) weights.GetDim()});

    std::ofstream json(dir / "cpp_result.json");
    json << std::setprecision(17) << "{\"seconds\": " << seconds
        << ", \"iterations\": " << iterations
        << ", \"kl\": " << optimizer.GetPrescription(0)->GetLastKL() << "}\n";
    std::printf("C++ optimizer: %.1f s, %d iterations, KL %.6g\n",
        seconds, iterations, (double) optimizer.GetPrescription(0)->GetLastKL());
}

}  // namespace

int main(int argc, char** argv)
{
    if (argc < 3 || argc > 4 || (argc == 4 && std::string(argv[3]) != "--optimize"))
    {
        std::fprintf(stderr,
            "usage: plan_export <plan.brim | --phantom> <output folder> [--optimize]\n");
        return 2;
    }

    try
    {
        std::unique_ptr<PhantomPlan> phantom;
        dH::LoadedPlan loaded;
        dH::PlanOptimizer* optimizer;
        if (std::string(argv[1]) == "--phantom")
        {
            phantom.reset(new PhantomPlan());
            optimizer = phantom->optimizer.get();
        }
        else
        {
            std::ifstream is(argv[1], std::ios::binary);
            if (!is)
                throw std::runtime_error(std::string("cannot open ") + argv[1]);
            dH::LoadPlan(is, loaded);
            optimizer = loaded.m_pOptimizer.get();
        }
        if (optimizer->GetPlan()->GetTotalBeamletCount() == 0)
            throw std::runtime_error("the plan has no beamlets");

        // as PlanOptimizer::Optimize does
        optimizer->GetPyramid()->CalcPencilSubBeamlets();
        for (int level = 1; level < dH::PlanPyramid::MAX_SCALES; ++level)
            optimizer->GetPrescription(level)->UpdateTerms(optimizer->GetPrescription(0));

        const fs::path dir(argv[2]);
        for (int level = 0; level < dH::PlanPyramid::MAX_SCALES; ++level)
            exportLevel(*optimizer, level, dir / ("level" + std::to_string(level)));
        exportBeamlets(optimizer->GetPlan(), dir / "beamlets");
        if (argc == 4)
            runOptimizer(*optimizer, dir);
    }
    catch (const std::exception& e)
    {
        std::fprintf(stderr, "plan_export: %s\n", e.what());
        return 1;
    }
    return 0;
}
