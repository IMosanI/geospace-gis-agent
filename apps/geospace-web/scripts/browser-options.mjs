// Shared GIS components embed scoped styles as strings. Keep the independent
// browser build aligned with that contract and use one React installation.
export function browserOptions(app) {
  return {loader:{'.css':'text'},alias:{react:app+'/node_modules/react','react-dom':app+'/node_modules/react-dom'}};
}
