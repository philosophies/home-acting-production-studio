// Every visible word against what is painted behind it. Pictures and fades behind text are judged by the colour under them.
const faint=()=>{const pen=document.createElement('canvas').getContext('2d',{willReadFrequently:true}),memo={};
 const rgba=c=>memo[c]??=(()=>{pen.clearRect(0,0,1,1);pen.fillStyle=c;pen.fillRect(0,0,1,1);const d=pen.getImageData(0,0,1,1).data;return [d[0],d[1],d[2],d[3]/255]})();
 const over=(a,b)=>[0,1,2].map(i=>a[i]*a[3]+b[i]*(1-a[3])),lum=v=>{v=v.map(n=>(n/=255)<=.04045?n/12.92:((n+.055)/1.055)**2.4);return .05+v[0]*.2126+v[1]*.7152+v[2]*.0722},out=new Set();
 for(const e of document.querySelectorAll('body *')){
  const own=[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim())||/^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName)&&!/range|checkbox|radio/.test(e.type);
  if(!own||!e.checkVisibility({opacityProperty:true,visibilityProperty:true})||e.closest(':disabled,[aria-disabled=true],dialog:not([open]),video,option'))continue;const s=getComputedStyle(e),r=e.getBoundingClientRect();if(parseFloat(s.fontSize)<6||r.width<3||r.height<3)continue;
  const stack=[];let dim=1;for(let p=e;p;p=p.id==='status'&&s.position==='fixed'?document.querySelector('#vloPanel'):p.parentElement){const c=getComputedStyle(p);dim*=+c.opacity;stack.push(rgba(c.backgroundColor));if(stack.at(-1)[3]===1)break}
  if(dim<.99)continue;let bg=[255,255,255];for(const c of stack.reverse())bg=over(c,bg);
  let k=lum(over(rgba(s.color),bg))/lum(bg);k=Math.max(k,1/k);if(k<(parseFloat(s.fontSize)>=24?3:4.5))out.add(k.toFixed(1)+' '+(e.textContent.trim()||e.value||e.tagName).slice(0,24))}
 return [...out]};
module.exports=faint;
