import test from "node:test";
import assert from "node:assert/strict";
import {
  dataBounds,
  decodeQueryField,
  encodeQueryField,
  DEFAULT_QUERY,
  MAX_UPLOAD_BYTES,
  queryInput,
  validateUpload,
} from "../src/lib/workflow.ts";
const empty = { type: "FeatureCollection" as const, features: [] };
test("upload preserves source properties and feature IDs", () => {
  const original = {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        id: "facility-1",
        properties: { category: "hospital", capacity: 120 },
        geometry: { type: "Point", coordinates: [114.1, 22.3] },
      },
    ],
  };
  assert.deepEqual(validateUpload(JSON.stringify(original), 500), original);
});
test("upload byte and feature caps apply before server submission", () => {
  assert.throws(
    () => validateUpload(JSON.stringify(empty), MAX_UPLOAD_BYTES + 1),
    /5 MiB/,
  );
  assert.throws(
    () =>
      validateUpload(
        JSON.stringify({ ...empty, features: Array(10001).fill({}) }),
        1000,
      ),
    /10000/,
  );
  assert.equal(
    validateUpload(
      JSON.stringify({ ...empty, features: Array(10000).fill({}) }),
      MAX_UPLOAD_BYTES,
    ).features.length,
    10000,
  );
});
test("malformed JSON and standalone features are rejected", () => {
  assert.throws(() => validateUpload("{", 1), /JSON/);
  assert.throws(
    () => validateUpload('{"type":"Feature","geometry":null}', 100),
    /FeatureCollection/,
  );
});
test("unfiltered queries send only dataset_id", () =>
  assert.deepEqual(queryInput("d1", DEFAULT_QUERY), { dataset_id: "d1" }));
test("query value types stay explicit, including false and null", () => {
  assert.deepEqual(
    queryInput("d1", {
      ...DEFAULT_QUERY,
      field: "capacity",
      operator: "gte",
      valueType: "number",
      value: "100",
    }),
    { dataset_id: "d1", field: "capacity", operator: "gte", value: 100 },
  );
  assert.equal(
    queryInput("d1", { ...DEFAULT_QUERY, field: "category", value: "100" })
      .value,
    "100",
  );
  assert.equal(
    queryInput("d1", {
      ...DEFAULT_QUERY,
      field: "enabled",
      valueType: "boolean",
      value: "false",
    }).value,
    false,
  );
  assert.equal(
    queryInput("d1", { ...DEFAULT_QUERY, field: "optional", valueType: "null" })
      .value,
    null,
  );
  assert.equal(
    queryInput("d1", { ...DEFAULT_QUERY, field: "category", value: "" }).value,
    "",
  );
});
test("invalid query comparisons are rejected instead of coercing", () => {
  assert.throws(
    () =>
      queryInput("d1", {
        ...DEFAULT_QUERY,
        field: "capacity",
        operator: "gte",
        value: "100",
      }),
    /数值/,
  );
  assert.throws(
    () =>
      queryInput("d1", {
        ...DEFAULT_QUERY,
        field: "capacity",
        valueType: "number",
        value: "",
      }),
    /数值/,
  );
  assert.throws(
    () =>
      queryInput("d1", {
        ...DEFAULT_QUERY,
        field: "capacity",
        valueType: "number",
        value: "Infinity",
      }),
    /数值/,
  );
  assert.throws(
    () =>
      queryInput("d1", {
        ...DEFAULT_QUERY,
        field: "category",
        operator: "contains",
        valueType: "boolean",
        value: "true",
      }),
    /字符串/,
  );
});
test("bbox rejects missing coordinates, reversal and nonfinite/range values", () => {
  for (const bbox of [
    ",0,1,2",
    "1,2,0,3",
    "0,3,1,2",
    "0,0,181,1",
    "0,-91,1,2",
    "0,0,NaN,1",
    "0,1,2",
    "114,22,114,22",
    "114,22,114,23",
    "114,22,115,22",
  ])
    assert.throws(() => queryInput("d1", { ...DEFAULT_QUERY, bbox }), /bbox/);
  assert.deepEqual(
    queryInput("d1", { ...DEFAULT_QUERY, bbox: "114,22,115,23" }).bbox,
    [114, 22, 115, 23],
  );
});
test("empty bounds and user-declared bbox do not cause fake positioning", () => {
  assert.equal(dataBounds(empty), null);
  assert.equal(dataBounds({ ...empty, bbox: [1, 2, 3, 4] }), null);
});
test("fit bounds traverses points, multilines, multipolygons and polygon holes", () => {
  const data = {
    type: "FeatureCollection" as const,
    features: [
      {
        type: "Feature" as const,
        properties: {},
        geometry: {
          type: "MultiPoint" as const,
          coordinates: [
            [4, 5],
            [6, 7],
          ],
        },
      },
      {
        type: "Feature" as const,
        properties: {},
        geometry: {
          type: "MultiLineString" as const,
          coordinates: [
            [
              [-3, 2],
              [0, 3],
            ],
          ],
        },
      },
      {
        type: "Feature" as const,
        properties: {},
        geometry: {
          type: "MultiPolygon" as const,
          coordinates: [
            [
              [
                [1, 1],
                [8, 1],
                [8, 9],
                [1, 1],
              ],
              [
                [2, 2],
                [3, 2],
                [2, 2],
              ],
            ],
          ],
        },
      },
    ],
  };
  assert.deepEqual(dataBounds(data), [-3, 1, 8, 9]);
});

test("adjacent unsafe integer IDs and nested numeric properties are rejected before upload", () => {
  for (const integer of [
    "9007199254740992",
    "9007199254740993",
    "18446744073709551614",
    "18446744073709551615",
    "-9007199254740992",
  ]) {
    const jsonId =
      '{"type":"Feature","id":' +
      integer +
      ',"properties":{},"geometry":{"type":"Point","coordinates":[114,22]}}';
    const jsonProperty =
      '{"type":"Feature","properties":{"nested":{"values":[' +
      integer +
      ']}},"geometry":{"type":"Point","coordinates":[114,22]}}';
    for (const feature of [jsonId, jsonProperty])
      assert.throws(
        () =>
          validateUpload(
            '{"type":"FeatureCollection","features":[' + feature + "]}",
            1000,
          ),
        /字符串 ID|字符串属性/,
      );
    assert.throws(
      () =>
        validateUpload(
          '{"type":"FeatureCollection","features":[],"foreign":{"value":' +
            integer +
            "}}",
          1000,
        ),
      /安全精度/,
    );
  }
  assert.throws(
    () =>
      validateUpload(
        '{"type":"FeatureCollection","features":[],"value":1e400}',
        100,
      ),
    /非有限/,
  );
  const safe = validateUpload(
    '{"type":"FeatureCollection","features":[{"type":"Feature","id":"18446744073709551615","properties":{"count":9007199254740991,"large":"18446744073709551614"},"geometry":{"type":"Point","coordinates":[114,22]}}]}',
    1000,
  );
  assert.equal(safe.features[0].id, "18446744073709551615");
  assert.equal(safe.features[0].properties?.count, Number.MAX_SAFE_INTEGER);
  assert.equal(safe.features[0].properties?.large, "18446744073709551614");
});
test("unsafe integer eq values fail explicitly while adjacent string IDs remain distinct", () => {
  for (const value of [
    "9007199254740992",
    "9007199254740993",
    "18446744073709551614",
    "18446744073709551615",
  ]) {
    assert.throws(
      () =>
        queryInput("d1", {
          ...DEFAULT_QUERY,
          field: "large",
          operator: "eq",
          valueType: "number",
          value,
        }),
      /安全精度/,
    );
    assert.equal(
      queryInput("d1", {
        ...DEFAULT_QUERY,
        field: "large",
        operator: "eq",
        valueType: "string",
        value,
      }).value,
      value,
    );
  }
});
test("empty property field survives option encoding and becomes an explicit matching condition", () => {
  for (const field of [null, "", "null", "不筛选属性", 'a"b', "category"])
    assert.equal(decodeQueryField(encodeQueryField(field)), field);
  const input = queryInput("d1", {
    ...DEFAULT_QUERY,
    field: decodeQueryField(encodeQueryField("")),
    operator: "eq",
    value: "hospital",
  });
  assert.deepEqual(input, {
    dataset_id: "d1",
    field: "",
    operator: "eq",
    value: "hospital",
  });
  assert.notDeepEqual(input, queryInput("d1", DEFAULT_QUERY));
});
