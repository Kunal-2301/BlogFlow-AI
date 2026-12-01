import next from "eslint-config-next";
export default [
  ...next,
  // Article images come from user uploads / the API media route with dynamic URLs; next/image's loader config adds no value here.
  { rules: { "@next/next/no-img-element": "off" } },
  { ignores: [".next/**", "node_modules/**"] },
];
