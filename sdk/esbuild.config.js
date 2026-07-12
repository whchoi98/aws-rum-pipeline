const esbuild = require('esbuild');

const shared = { entryPoints: ['src/index.ts'], bundle: true, sourcemap: true };

Promise.all([
  esbuild.build({ ...shared, format: 'esm',  outfile: 'dist/index.mjs' }),
  esbuild.build({ ...shared, format: 'cjs',  outfile: 'dist/index.cjs' }),
  esbuild.build({ ...shared, format: 'iife', outfile: 'dist/rum-sdk.min.js',
    globalName: 'RumSDK', minify: true,
    // globalName은 export 네임스페이스({ RumSDK: class })를 노출하므로
    // 문서 스니펫(window.RumSDK.init)과 일치하도록 클래스로 언랩한다.
    footer: { js: 'RumSDK=RumSDK.RumSDK;' } }),
]).catch(() => process.exit(1));
