/* Pre-paint fallback for the site default scheme.

   coreforge 1.4.1's generated theme-boot.js hardcodes "petrol" as the scheme
   fallback, so a site whose theme.defaultScheme is another preset flashes the
   petrol palette until hydration. This runs after the generated boot and only
   fills the gap when the visitor has no stored choice. Remove it once
   coreforge's boot reads theme.defaultScheme. */
(function () {
  try {
    if (localStorage.getItem('site-paint-scheme')) return;
    var scheme = 'bestiary';
    if (scheme !== 'petrol') document.documentElement.dataset.scheme = scheme;
  } catch (e) {}
})()
