// Learn more https://docs.expo.io/guides/customizing-metro
const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);

// Rive 애니메이션 파일(.riv)을 require() 로 번들에 포함한다.
config.resolver.assetExts.push('riv');

module.exports = config;
