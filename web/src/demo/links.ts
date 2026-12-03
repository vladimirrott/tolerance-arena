/**
 * The only absolute addresses in the web source: plain anchors to this repository on github.com.
 * The demo never requests them; a click on a link leaves the page. tests/relative-base.test.ts
 * allows this one file and checks that every address in it starts with the repository link.
 */
export const REPO_URL = "https://github.com/vladimirrott/tolerance-arena";
export const INSTALL_URL = `${REPO_URL}/blob/main/docs/install.md`;
