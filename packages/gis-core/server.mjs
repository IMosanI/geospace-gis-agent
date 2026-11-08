export {registerCore} from './src/server-routes.mjs';
export {clientFor, validateCall, backendOrigin} from './src/gateway.mjs';
export {createManagedRuntime, runtimeCompatibilityProblem,resolveRuntimeRoot} from './src/managed-runtime.mjs';
export {NativeExtensions, createSynchronizer, definitions, components, coreCapabilities} from './src/native-extensions.mjs';
export {probeService, CORE_VERSION} from './src/service-status.mjs';
export {wasmAssetRoute} from './src/wasm-asset-route.mjs';
export {projectPackageRoute} from './src/project-package-route.mjs';
export {wmsTileRoute} from './src/wms-route.mjs';
