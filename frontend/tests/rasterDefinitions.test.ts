import test from "node:test";
import assert from "node:assert/strict";
import { rasterDefinitions, mapDefinition, scientificSourcePatch } from "../src/modules/rasterDefinitions.ts";
import { toolRegistry } from "../src/modules/registry.ts";
import type { Artifact } from "../src/types.ts";

const definition = (id: string) => {
  const found = rasterDefinitions.find(item => item.id === id);
  assert.ok(found);
  return found;
};

test("all fifteen registry tools include raster definitions and map contracts", () => {
  assert.equal(toolRegistry.definitions.length, 15);
  for (const item of [...rasterDefinitions, mapDefinition]) assert.equal(toolRegistry.require(item.id).id, item.id);
});

test("NDVI retains quality classes and leaves empty calibration overrides absent", () => {
  const item = definition("raster.ndvi");
  const draft = {...item.defaultDraft(), rasterId: "synthetic", quality_band: "3", quality_values: "4, 5,6"};
  const before = structuredClone(draft);
  assert.deepEqual(item.buildInput(draft), {source: {kind: "raster", id: "synthetic"}, red_band: 1, nir_band: 2, quality_band: 3, quality_values: [4,5,6]});
  assert.deepEqual(draft, before);
  const calibrated = item.buildInput({...draft, red_scale: "0.0001", red_offset: "-0.1", nir_scale: "0.0001", nir_offset: "-0.1"});
  assert.equal(calibrated.red_scale, .0001);
  assert.equal(calibrated.nir_offset, -.1);
  const other = item.defaultDraft();
  other.red_band = "8";
  assert.equal(item.defaultDraft().red_band, "1");
});

test("raster input rejects missing resources and invalid finite numeric fields", () => {
  for (const item of rasterDefinitions) assert.throws(() => item.buildInput(item.defaultDraft()), /栅格/);
  const item = definition("raster.threshold");
  for (const minimum of ["", " ", "NaN", "Infinity", "1e400", "9007199254740992"]) {
    assert.throws(() => item.buildInput({...item.defaultDraft(), rasterId: "r", minimum}), /数值/);
  }
  const ndvi = definition("raster.ndvi");
  assert.throws(() => ndvi.buildInput({...ndvi.defaultDraft(), rasterId: "r", quality_values: "4,,5"}), /数值/);
});

test("InSAR uses its explicit units binding and preserves reference text", () => {
  const item = definition("insar.normalize");
  const input = item.buildInput({...item.defaultDraft(), rasterId: "los", quantity: "velocity", insarUnit: "m/year", positive_direction: "away", reference: "synthetic stable pixel"});
  assert.equal(input.unit, "m/year");
  assert.equal(input.reference, "synthetic stable pixel");
  assert.equal(input.insarUnit, undefined);
  assert.deepEqual(input.source, {kind: "raster", id: "los"});
});

test("map source bindings and output artifact contracts are strict", () => {
  assert.throws(() => mapDefinition.buildInput(mapDefinition.defaultDraft()), /请选择/);
  assert.throws(() => mapDefinition.buildInput({...mapDefinition.defaultDraft(), sourceMode: "artifact", sourceId: "dataset"}), /请选择/);
  assert.deepEqual(mapDefinition.buildInput({...mapDefinition.defaultDraft(), sourceId: "dataset"}).source, {kind: "dataset", id: "dataset"});
  assert.deepEqual(mapDefinition.buildInput({...mapDefinition.defaultDraft(), sourceMode: "artifact", artifactId: "saved"}).source, {kind: "artifact", id: "saved"});
  const artifact = (type: string) => ({type}) as Artifact;
  assert.equal(mapDefinition.acceptArtifact(artifact("MapLayout")), true);
  assert.equal(mapDefinition.acceptArtifact(artifact("RasterResult")), false);
  for (const item of rasterDefinitions) {
    const output = ["raster.points", "insar.anomaly"].includes(item.id) ? "FeatureCollection" : "RasterResult";
    assert.equal(item.acceptArtifact(artifact(output)), true);
    assert.equal(item.acceptArtifact(artifact("MapLayout")), false);
  }
});

test("switching to an undeclared source clears every prior InSAR scientific field", () => {
  const declared = {insar: {quantity: "velocity", unit: "m/year", positive_direction: "away", reference: "source A"}};
  const before = structuredClone(declared);
  const current = scientificSourcePatch("known", declared, "insar");
  assert.deepEqual(current, {rasterId: "known", quantity: "velocity", insarUnit: "m/year", positive_direction: "away", reference: "source A"});
  const switched = {...current, ...scientificSourcePatch("unknown", undefined, "insar")};
  assert.deepEqual(switched, {rasterId: "unknown", quantity: "", insarUnit: "", positive_direction: "", reference: ""});
  assert.deepEqual(declared, before);
});

test("normalized operation metadata supplies canonical output unit and toward direction", () => {
  const provenance = {operation: {quantity: "velocity", input_unit: "m/year", output_unit: "mm/year", input_positive_direction: "away", output_positive_direction: "toward", reference: "stable reference"}};
  const patch = scientificSourcePatch("normalized", provenance, "insar");
  const item = definition("insar.anomaly");
  const input = item.buildInput({...item.defaultDraft(), ...patch});
  assert.equal(input.unit, "mm/year");
  assert.equal(input.positive_direction, "toward");
  assert.equal(input.reference, "stable reference");
  assert.deepEqual(input.source, {kind: "raster", id: "normalized"});
  assert.equal(scientificSourcePatch("reflectance", provenance, "reflectance").insarUnit, "");
});


test("InSAR context IDs never supply scientific assumptions or executable defaults", () => {
  for (const id of ["insar.describe", "insar.normalize", "insar.anomaly"]) {
    const item = definition(id);
    const draft = {...item.defaultDraft(), ...scientificSourcePatch("unknown-context", undefined)};
    assert.equal(draft.quantity, "");
    assert.equal(draft.insarUnit, "");
    assert.equal(draft.positive_direction, "");
    assert.equal(draft.reference, "");
    assert.throws(() => item.buildInput({...draft, reference: "user reference"}), /请核对/);
  }
});
