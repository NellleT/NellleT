<template>
  <span class="logo"><span class="sr">Вжух</span><span aria-hidden="true" class="a">ВЖУХ</span><span aria-hidden="true" class="b">ВЖУХ</span></span>
</template>

<style scoped>
/* Слово разрезано наискосок, половинки разъехались. */
.logo { position: relative; display: inline-block; font: 400 1.7rem/1.2 var(--clip); color: var(--ink); }
.a, .b { display: block; transition: transform 0.18s cubic-bezier(0.2, 0.8, 0.2, 1); }
.a { clip-path: polygon(-10% -20%, 110% -20%, 110% 38%, -10% 72%); transform: translate(2px, -1.5px); }
.b { position: absolute; inset: 0; clip-path: polygon(-10% 72%, 110% 38%, 110% 120%, -10% 120%); transform: translate(-1px, 1.5px); }
.logo:hover .a { transform: translate(5px, -3px); }
.logo:hover .b { transform: translate(-4px, 3px); }
</style>
