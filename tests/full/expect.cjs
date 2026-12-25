// An expected result, written down before anything is pressed, and how it is compared with what came out.
const words=t=>String(t).toLowerCase().replace(/[’']/g,'').replace(/[^a-z0-9]+/g,' ').trim(),show=x=>typeof x==='string'?x:JSON.stringify(x);
const about=(n,by)=>({about:n,by}),says=t=>({says:t}),has=t=>({has:t}),lacks=t=>({lacks:t});            // expected values that aren't exact
const near=(a,b)=>{a=words(a).replace(/ /g,'');b=words(b).replace(/ /g,'');const m=[...Array(b.length+1).keys()];for(let i=1;i<=a.length;i++){let d=m[0];m[0]=i;for(let j=1;j<=b.length;j++){const t=m[j];m[j]=Math.min(m[j]+1,m[j-1]+1,d+(a[i-1]!==b[j-1]));d=t}}return 1-m[b.length]/Math.max(1,a.length,b.length)};
const same=(want,got)=>want?.about!==undefined?Math.abs(got-want.about)<=want.by:want?.says!==undefined?near(want.says,got)>.88:want?.has!==undefined?String(got).includes(want.has):want?.lacks!==undefined?!String(got).toLowerCase().includes(want.lacks.toLowerCase())
 :Array.isArray(want)?Array.isArray(got)&&want.length===got.length&&want.every((w,i)=>same(w,got[i])):want&&typeof want==='object'?!!got&&Object.keys(want).every(k=>same(want[k],got[k])):want===got;
const wrong=(want,got)=>Object.keys(want).filter(k=>!same(want[k],got?.[k])).map(k=>`${k}: expected ${show(want[k])}, got ${show(got?.[k])}`).join('; ');
module.exports={words,show,about,says,has,lacks,near,same,wrong};
