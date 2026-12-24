
'use strict';
const paths = {
 book:'M12 6C8 3 5 4 2 4.8v14c3-1 6-1 10 1.2 4-2.2 7-2.2 10-1.2v-14C19 4 16 3 12 6Zm0 0v14',
 folder:'M3 6a2 2 0 0 1 2-2h5l2 2.4h7a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6Zm0 4h18',
 chevron:'m6 9 6 6 6-6', next:'m9 5 7 7-7 7', back:'m15 5-7 7 7 7',
 eye:'M2 12S5.5 5 12 5s10 7 10 7-3.5 7-10 7S2 12 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
 eyeoff:'M3 3l18 18M9.5 5.35A10 10 0 0 1 12 5c6.5 0 10 7 10 7s-.9 1.8-2.75 3.6M5.8 7.4C3.3 9.4 2 12 2 12s3.5 7 10 7a10 10 0 0 0 4.45-1',
 contrast:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 2v20M15 4v16M18 6v12M20.5 8.5v7',
 pin:'m15 3 6 6m-1.25-1.25-5 5-.25 4.5-1.5 1.5L5.25 11l1.5-1.5 4.5-.25 5-5M9 15l-6 6',
 sun:'M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
 moon:'M20.7 14.1A9 9 0 1 1 9.9 3.3 8 8 0 0 0 20.7 14.1Z',
 graph:'M7.5 12H10a2 2 0 0 0 2-2V7a2 2 0 0 1 2-2h2M8 12h2a2 2 0 0 1 2 2v3a2 2 0 0 0 2 2h2M2 9h5.5v6H2ZM16 2h6v6h-6Zm0 14h6v6h-6Z',
 list:'M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1',
 gantt:'M3 3v17h18M7 6h7M10 11h10M7 16h4',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
 check:'m5 12 4 4L19 6', completed:'m5 12 4 4L19 6',
 failed:'M12 7v5m0 5h.01M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20Z',
 close:'M6 6l12 12M6 18 18 6', stopped:'M6 6l12 12M6 18 18 6',
 wait:'M8 6v12M16 6v12', waiting:'M8 6v12M16 6v12', running:'M21 12a9 9 0 1 1-9-9',
 unknown:'M9 9a3 3 0 1 1 4 3l-1 1v1m0 3h.01M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20Z',
 broadcast:'M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm2-5a7 7 0 0 1 0 10M7 7a7 7 0 0 0 0 10M20 4a11 11 0 0 1 0 16M4 4a11 11 0 0 0 0 16',
 history:'M4 6v5h5M4 11a8.5 8.5 0 1 1 1 6M12 7.5V12l3 2',
 terminal:'m4 5 7 7-7 7m9-1h7',
 tool:'M14 3a6 6 0 0 0-6 8l-5 5a3.5 3.5 0 0 0 5 5l5-5a6 6 0 0 0 8-7l-4 4-5-5 4-4Z',
 start:'m7 5 12 7-12 7Z', end:'m5 12 4 4L19 6',
 message:'M4 4h16v13H9l-5 4ZM8 9h8m-8 4h5', chat:'M4 4h16v13H9l-5 4ZM8 9h8m-8 4h5',
 file:'M6 3h8l4 4v14H6ZM13 3v5h5M9 12h6m-6 4h4',
 edit:'M4 20h4L20 8a2.9 2.9 0 0 0-4-4L4 16ZM13 7l4 4',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 report:'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm2 9 3 3 5-6',
 web:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2c-5 5-5 15 0 20 5-5 5-15 0-20Z',
 image:'M3 3h18v18H3Zm0 13 6-6 5 5 3-3 4 4',
 retry:'M4 6v5h5M4 11a8.5 8.5 0 1 1 1 6',
};
function ico(name,size=17){
 const path=paths[name]||paths[name==='fork'?'graph':name==='plan'?'list':'tool'];
 return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
}

const colors=['#9360d9','#12a17b','#e47735','#ba61bd','#2e8adb','#e45679'];
function hubSymbol(){
 return '<span class="queen">'+bee(-1,agents.some(alive)?'running':'')+'</span><b class="glint g1"></b><b class="glint g2"></b><b class="glint g3"></b>';
}

Object.assign(paths,{
 float:'M12 18H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2v3M12 12h10v8H12zM6 7h.2m2.8 0h.2',
 panel:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm10 0v16',
 grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
 undo:'m8 4-5 5 5 5M3 9h11a6 6 0 1 1 0 12h-3',
 flow:'M5 3h9l4 4v3m-5-7v5h5M5 3v18h7m1-6h9m-3-3 3 3-3 3',
 sleep:'M3 12h7l-7 8h7M13 4h8l-8 9h8',
 trace:'M5 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm14 12a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM7 6h10a3 3 0 0 1 0 6H7a3 3 0 0 0 0 6h10',
 plus:'M12 5v14M5 12h14',minus:'M5 12h14', more:'M5 12h.01M12 12h.01M19 12h.01',
 bolt:'M13 2 4 14h7l-1 8 10-12h-8z',
 connect:'M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
 crown:'m3 6 4 4 5-7 5 7 4-4-2 11H5L3 6Zm3 15h12',
 arrow:'M12 20V4m-7 7 7-7 7 7',
 right:'M4 12h16m-7-7 7 7-7 7',
 send:'m3 3 18 9-18 9 3-9-3-9Zm3 9h15',
 inbox:'M3 11 6 4h12l3 7v8H3v-8Zm0 1h6l1.5 3h3l1.5-3h6',
 copy:'M8 8h12v13H8zM4 16H3V3h12v1',
 expand:'M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5',
 pulse:'M2 12h5l3-8 4 16 3-8h5',
 layers:'m12 2 10 5-10 5L2 7l10-5ZM2 12l10 5 10-5M2 17l10 5 10-5',
 ticket:'M3 6h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4V6Zm12 0v12',
 gear:'M9.5 3.5 10 2h4l.6 2.4 2.3 1.3 2.4-.7 2 3.5-1.9 1.8v3l1.9 1.9-2 3.4-2.5-.7-2.2 1.3L14 22h-4l-.6-2.8-2.3-1.3-2.5.7-2-3.4 2-1.9v-3l-2-1.8 2-3.5 2.5.7 2.3-1.3zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
 sliders:'M3 7h5m4 0h9M3 17h9m4 0h5M8 5h4v4H8zM12 15h4v4h-4z',
 dots:'M4 12a1 1 0 1 0 .01 0M12 12a1 1 0 1 0 .01 0M20 12a1 1 0 1 0 .01 0',
 person:'M8 7a4 4 0 1 0 8 0 4 4 0 0 0-8 0Zm-4 14a8 7 0 0 1 16 0',
 lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',
 trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
 info:'M2 12a10 10 0 1 1 20 0 10 10 0 1 1-20 0ZM12 11v6m0-10v.1',
 fold:'m6 15 6-6 6 6',hex:'m12 2 9 5v10l-9 5-9-5V7z',folderadd:'M2 18V6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Zm10-8v7m-3.5-3.5h7',
 bars:'M4 20V9m5 11V4m6 16v-7m5 7V7',
 sparkle:'m12 2 2.8 7.2L22 12l-7.2 2.8L12 22l-2.8-7.2L2 12l7.2-2.8Z',
 checkfile:'M4 3h10l5 5v13H4ZM8 14l3 3 5-6',
 resume:'M4 5v14M10 5l10 7-10 7Z',
 pause:'M6 5h3v14H6zM15 5h3v14h-3z',stop:'M5 5h14v14H5z',
 drag:'M8 5h.2M8 12h.2M8 19h.2m7.8-14h.2M16 12h.2m-.2 7h.2',
 branch:'M6 4v12a3 3 0 1 0 2 2H6M6 13a12 7 0 0 0 12-7m-2-2a2 2 0 1 0 4 0 2 2 0 0 0-4 0Z',
 terminal:'M3 4h18v16H3zM7 9l3 3-3 3m6 0h4',
});

