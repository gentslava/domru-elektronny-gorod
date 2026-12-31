var tt=Object.defineProperty,it=Object.getOwnPropertyDescriptor,c=(e,t,i,s)=>{for(var r=s>1?void 0:s?it(t,i):t,a=e.length-1,n;a>=0;a--)(n=e[a])&&(r=(s?n(t,i,r):n(r))||r);return s&&r&&tt(t,i,r),r},W=globalThis,ce=W.ShadowRoot&&(W.ShadyCSS===void 0||W.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,de=Symbol(),be=new WeakMap,He=class{constructor(e,t,i){if(this._$cssResult$=!0,i!==de)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=e,this.t=t}get styleSheet(){let e=this.o,t=this.t;if(ce&&e===void 0){let i=t!==void 0&&t.length===1;i&&(e=be.get(t)),e===void 0&&((this.o=e=new CSSStyleSheet).replaceSync(this.cssText),i&&be.set(t,e))}return e}toString(){return this.cssText}},st=e=>new He(typeof e=="string"?e:e+"",void 0,de),A=(e,...t)=>{let i=e.length===1?e[0]:t.reduce((s,r,a)=>s+(n=>{if(n._$cssResult$===!0)return n.cssText;if(typeof n=="number")return n;throw Error("Value passed to 'css' function must be a 'css' function result: "+n+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(r)+e[a+1],e[0]);return new He(i,e,de)},rt=(e,t)=>{if(ce)e.adoptedStyleSheets=t.map(i=>i instanceof CSSStyleSheet?i:i.styleSheet);else for(let i of t){let s=document.createElement("style"),r=W.litNonce;r!==void 0&&s.setAttribute("nonce",r),s.textContent=i.cssText,e.appendChild(s)}},ye=ce?e=>e:e=>e instanceof CSSStyleSheet?(t=>{let i="";for(let s of t.cssRules)i+=s.cssText;return st(i)})(e):e,{is:at,defineProperty:nt,getOwnPropertyDescriptor:ot,getOwnPropertyNames:ut,getOwnPropertySymbols:lt,getPrototypeOf:ct}=Object,Z=globalThis,we=Z.trustedTypes,dt=we?we.emptyScript:"",ht=Z.reactiveElementPolyfillSupport,L=(e,t)=>e,G={toAttribute(e,t){switch(t){case Boolean:e=e?dt:null;break;case Object:case Array:e=e==null?e:JSON.stringify(e)}return e},fromAttribute(e,t){let i=e;switch(t){case Boolean:i=e!==null;break;case Number:i=e===null?null:Number(e);break;case Object:case Array:try{i=JSON.parse(e)}catch{i=null}}return i}},he=(e,t)=>!at(e,t),xe={attribute:!0,type:String,converter:G,reflect:!1,useDefault:!1,hasChanged:he};Symbol.metadata??=Symbol("metadata"),Z.litPropertyMetadata??=new WeakMap;var O=class extends HTMLElement{static addInitializer(e){this._$Ei(),(this.l??=[]).push(e)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(e,t=xe){if(t.state&&(t.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(e)&&((t=Object.create(t)).wrapped=!0),this.elementProperties.set(e,t),!t.noAccessor){let i=Symbol(),s=this.getPropertyDescriptor(e,i,t);s!==void 0&&nt(this.prototype,e,s)}}static getPropertyDescriptor(e,t,i){let{get:s,set:r}=ot(this.prototype,e)??{get(){return this[t]},set(a){this[t]=a}};return{get:s,set(a){let n=s?.call(this);r?.call(this,a),this.requestUpdate(e,n,i)},configurable:!0,enumerable:!0}}static getPropertyOptions(e){return this.elementProperties.get(e)??xe}static _$Ei(){if(this.hasOwnProperty(L("elementProperties")))return;let e=ct(this);e.finalize(),e.l!==void 0&&(this.l=[...e.l]),this.elementProperties=new Map(e.elementProperties)}static finalize(){if(this.hasOwnProperty(L("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(L("properties"))){let t=this.properties,i=[...ut(t),...lt(t)];for(let s of i)this.createProperty(s,t[s])}let e=this[Symbol.metadata];if(e!==null){let t=litPropertyMetadata.get(e);if(t!==void 0)for(let[i,s]of t)this.elementProperties.set(i,s)}this._$Eh=new Map;for(let[t,i]of this.elementProperties){let s=this._$Eu(t,i);s!==void 0&&this._$Eh.set(s,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(e){let t=[];if(Array.isArray(e)){let i=new Set(e.flat(1/0).reverse());for(let s of i)t.unshift(ye(s))}else e!==void 0&&t.push(ye(e));return t}static _$Eu(e,t){let i=t.attribute;return i===!1?void 0:typeof i=="string"?i:typeof e=="string"?e.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(e=>this.enableUpdating=e),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(e=>e(this))}addController(e){(this._$EO??=new Set).add(e),this.renderRoot!==void 0&&this.isConnected&&e.hostConnected?.()}removeController(e){this._$EO?.delete(e)}_$E_(){let e=new Map,t=this.constructor.elementProperties;for(let i of t.keys())this.hasOwnProperty(i)&&(e.set(i,this[i]),delete this[i]);e.size>0&&(this._$Ep=e)}createRenderRoot(){let e=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return rt(e,this.constructor.elementStyles),e}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(e=>e.hostConnected?.())}enableUpdating(e){}disconnectedCallback(){this._$EO?.forEach(e=>e.hostDisconnected?.())}attributeChangedCallback(e,t,i){this._$AK(e,i)}_$ET(e,t){let i=this.constructor.elementProperties.get(e),s=this.constructor._$Eu(e,i);if(s!==void 0&&i.reflect===!0){let r=(i.converter?.toAttribute!==void 0?i.converter:G).toAttribute(t,i.type);this._$Em=e,r==null?this.removeAttribute(s):this.setAttribute(s,r),this._$Em=null}}_$AK(e,t){let i=this.constructor,s=i._$Eh.get(e);if(s!==void 0&&this._$Em!==s){let r=i.getPropertyOptions(s),a=typeof r.converter=="function"?{fromAttribute:r.converter}:r.converter?.fromAttribute!==void 0?r.converter:G;this._$Em=s;let n=a.fromAttribute(t,r.type);this[s]=n??this._$Ej?.get(s)??n,this._$Em=null}}requestUpdate(e,t,i,s=!1,r){if(e!==void 0){let a=this.constructor;if(s===!1&&(r=this[e]),i??=a.getPropertyOptions(e),!((i.hasChanged??he)(r,t)||i.useDefault&&i.reflect&&r===this._$Ej?.get(e)&&!this.hasAttribute(a._$Eu(e,i))))return;this.C(e,t,i)}this.isUpdatePending===!1&&(this._$ES=this._$EP())}C(e,t,{useDefault:i,reflect:s,wrapped:r},a){i&&!(this._$Ej??=new Map).has(e)&&(this._$Ej.set(e,a??t??this[e]),r!==!0||a!==void 0)||(this._$AL.has(e)||(this.hasUpdated||i||(t=void 0),this._$AL.set(e,t)),s===!0&&this._$Em!==e&&(this._$Eq??=new Set).add(e))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}let e=this.scheduleUpdate();return e!=null&&await e,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(let[s,r]of this._$Ep)this[s]=r;this._$Ep=void 0}let i=this.constructor.elementProperties;if(i.size>0)for(let[s,r]of i){let{wrapped:a}=r,n=this[s];a!==!0||this._$AL.has(s)||n===void 0||this.C(s,void 0,r,n)}}let e=!1,t=this._$AL;try{e=this.shouldUpdate(t),e?(this.willUpdate(t),this._$EO?.forEach(i=>i.hostUpdate?.()),this.update(t)):this._$EM()}catch(i){throw e=!1,this._$EM(),i}e&&this._$AE(t)}willUpdate(e){}_$AE(e){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(e)),this.updated(e)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(e){return!0}update(e){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(e){}firstUpdated(e){}};O.elementStyles=[],O.shadowRootOptions={mode:"open"},O[L("elementProperties")]=new Map,O[L("finalized")]=new Map,ht?.({ReactiveElement:O}),(Z.reactiveElementVersions??=[]).push("2.1.2");var pe=globalThis,Ee=e=>e,K=pe.trustedTypes,$e=K?K.createPolicy("lit-html",{createHTML:e=>e}):void 0,Ie="$lit$",k=`lit$${Math.random().toFixed(9).slice(2)}$`,Ne="?"+k,pt=`<${Ne}>`,M=document,U=()=>M.createComment(""),H=e=>e===null||typeof e!="object"&&typeof e!="function",ge=Array.isArray,gt=e=>ge(e)||typeof e?.[Symbol.iterator]=="function",J=`[ 	
\f\r]`,F=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,ke=/-->/g,Ae=/>/g,C=RegExp(`>|${J}(?:([^\\s"'>=/]+)(${J}*=${J}*(?:[^ 	
\f\r"'\`<>=]|("|')|))|$)`,"g"),Ce=/'/g,Se=/"/g,je=/^(?:script|style|textarea|title)$/i,_t=e=>(t,...i)=>({_$litType$:e,strings:t,values:i}),u=_t(1),T=Symbol.for("lit-noChange"),d=Symbol.for("lit-nothing"),De=new WeakMap,D=M.createTreeWalker(M,129);function Ve(e,t){if(!ge(e)||!e.hasOwnProperty("raw"))throw Error("invalid template strings array");return $e!==void 0?$e.createHTML(t):t}var ft=(e,t)=>{let i=e.length-1,s=[],r,a=t===2?"<svg>":t===3?"<math>":"",n=F;for(let o=0;o<i;o++){let l=e[o],m,p,h=-1,b=0;for(;b<l.length&&(n.lastIndex=b,p=n.exec(l),p!==null);)b=n.lastIndex,n===F?p[1]==="!--"?n=ke:p[1]!==void 0?n=Ae:p[2]!==void 0?(je.test(p[2])&&(r=RegExp("</"+p[2],"g")),n=C):p[3]!==void 0&&(n=C):n===C?p[0]===">"?(n=r??F,h=-1):p[1]===void 0?h=-2:(h=n.lastIndex-p[2].length,m=p[1],n=p[3]===void 0?C:p[3]==='"'?Se:Ce):n===Se||n===Ce?n=C:n===ke||n===Ae?n=F:(n=C,r=void 0);let $=n===C&&e[o+1].startsWith("/>")?" ":"";a+=n===F?l+pt:h>=0?(s.push(m),l.slice(0,h)+Ie+l.slice(h)+k+$):l+k+(h===-2?o:$)}return[Ve(e,a+(e[i]||"<?>")+(t===2?"</svg>":t===3?"</math>":"")),s]},te=class qe{constructor({strings:t,_$litType$:i},s){let r;this.parts=[];let a=0,n=0,o=t.length-1,l=this.parts,[m,p]=ft(t,i);if(this.el=qe.createElement(m,s),D.currentNode=this.el.content,i===2||i===3){let h=this.el.content.firstChild;h.replaceWith(...h.childNodes)}for(;(r=D.nextNode())!==null&&l.length<o;){if(r.nodeType===1){if(r.hasAttributes())for(let h of r.getAttributeNames())if(h.endsWith(Ie)){let b=p[n++],$=r.getAttribute(h).split(k),N=/([.?@])?(.*)/.exec(b);l.push({type:1,index:a,name:N[2],strings:$,ctor:N[1]==="."?mt:N[1]==="?"?bt:N[1]==="@"?yt:Y}),r.removeAttribute(h)}else h.startsWith(k)&&(l.push({type:6,index:a}),r.removeAttribute(h));if(je.test(r.tagName)){let h=r.textContent.split(k),b=h.length-1;if(b>0){r.textContent=K?K.emptyScript:"";for(let $=0;$<b;$++)r.append(h[$],U()),D.nextNode(),l.push({type:2,index:++a});r.append(h[b],U())}}}else if(r.nodeType===8)if(r.data===Ne)l.push({type:2,index:a});else{let h=-1;for(;(h=r.data.indexOf(k,h+1))!==-1;)l.push({type:7,index:a}),h+=k.length-1}a++}}static createElement(t,i){let s=M.createElement("template");return s.innerHTML=t,s}};function P(e,t,i=e,s){if(t===T)return t;let r=s!==void 0?i._$Co?.[s]:i._$Cl,a=H(t)?void 0:t._$litDirective$;return r?.constructor!==a&&(r?._$AO?.(!1),a===void 0?r=void 0:(r=new a(e),r._$AT(e,i,s)),s!==void 0?(i._$Co??=[])[s]=r:i._$Cl=r),r!==void 0&&(t=P(e,r._$AS(e,t.values),r,s)),t}var vt=class{constructor(e,t){this._$AV=[],this._$AN=void 0,this._$AD=e,this._$AM=t}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(e){let{el:{content:t},parts:i}=this._$AD,s=(e?.creationScope??M).importNode(t,!0);D.currentNode=s;let r=D.nextNode(),a=0,n=0,o=i[0];for(;o!==void 0;){if(a===o.index){let l;o.type===2?l=new _e(r,r.nextSibling,this,e):o.type===1?l=new o.ctor(r,o.name,o.strings,this,e):o.type===6&&(l=new wt(r,this,e)),this._$AV.push(l),o=i[++n]}a!==o?.index&&(r=D.nextNode(),a++)}return D.currentNode=M,s}p(e){let t=0;for(let i of this._$AV)i!==void 0&&(i.strings!==void 0?(i._$AI(e,i,t),t+=i.strings.length-2):i._$AI(e[t])),t++}},_e=class We{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(t,i,s,r){this.type=2,this._$AH=d,this._$AN=void 0,this._$AA=t,this._$AB=i,this._$AM=s,this.options=r,this._$Cv=r?.isConnected??!0}get parentNode(){let t=this._$AA.parentNode,i=this._$AM;return i!==void 0&&t?.nodeType===11&&(t=i.parentNode),t}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(t,i=this){t=P(this,t,i),H(t)?t===d||t==null||t===""?(this._$AH!==d&&this._$AR(),this._$AH=d):t!==this._$AH&&t!==T&&this._(t):t._$litType$!==void 0?this.$(t):t.nodeType!==void 0?this.T(t):gt(t)?this.k(t):this._(t)}O(t){return this._$AA.parentNode.insertBefore(t,this._$AB)}T(t){this._$AH!==t&&(this._$AR(),this._$AH=this.O(t))}_(t){this._$AH!==d&&H(this._$AH)?this._$AA.nextSibling.data=t:this.T(M.createTextNode(t)),this._$AH=t}$(t){let{values:i,_$litType$:s}=t,r=typeof s=="number"?this._$AC(t):(s.el===void 0&&(s.el=te.createElement(Ve(s.h,s.h[0]),this.options)),s);if(this._$AH?._$AD===r)this._$AH.p(i);else{let a=new vt(r,this),n=a.u(this.options);a.p(i),this.T(n),this._$AH=a}}_$AC(t){let i=De.get(t.strings);return i===void 0&&De.set(t.strings,i=new te(t)),i}k(t){ge(this._$AH)||(this._$AH=[],this._$AR());let i=this._$AH,s,r=0;for(let a of t)r===i.length?i.push(s=new We(this.O(U()),this.O(U()),this,this.options)):s=i[r],s._$AI(a),r++;r<i.length&&(this._$AR(s&&s._$AB.nextSibling,r),i.length=r)}_$AR(t=this._$AA.nextSibling,i){for(this._$AP?.(!1,!0,i);t!==this._$AB;){let s=Ee(t).nextSibling;Ee(t).remove(),t=s}}setConnected(t){this._$AM===void 0&&(this._$Cv=t,this._$AP?.(t))}},Y=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(e,t,i,s,r){this.type=1,this._$AH=d,this._$AN=void 0,this.element=e,this.name=t,this._$AM=s,this.options=r,i.length>2||i[0]!==""||i[1]!==""?(this._$AH=Array(i.length-1).fill(new String),this.strings=i):this._$AH=d}_$AI(e,t=this,i,s){let r=this.strings,a=!1;if(r===void 0)e=P(this,e,t,0),a=!H(e)||e!==this._$AH&&e!==T,a&&(this._$AH=e);else{let n=e,o,l;for(e=r[0],o=0;o<r.length-1;o++)l=P(this,n[i+o],t,o),l===T&&(l=this._$AH[o]),a||=!H(l)||l!==this._$AH[o],l===d?e=d:e!==d&&(e+=(l??"")+r[o+1]),this._$AH[o]=l}a&&!s&&this.j(e)}j(e){e===d?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,e??"")}},mt=class extends Y{constructor(){super(...arguments),this.type=3}j(e){this.element[this.name]=e===d?void 0:e}},bt=class extends Y{constructor(){super(...arguments),this.type=4}j(e){this.element.toggleAttribute(this.name,!!e&&e!==d)}},yt=class extends Y{constructor(e,t,i,s,r){super(e,t,i,s,r),this.type=5}_$AI(e,t=this){if((e=P(this,e,t,0)??d)===T)return;let i=this._$AH,s=e===d&&i!==d||e.capture!==i.capture||e.once!==i.once||e.passive!==i.passive,r=e!==d&&(i===d||s);s&&this.element.removeEventListener(this.name,this,i),r&&this.element.addEventListener(this.name,this,e),this._$AH=e}handleEvent(e){typeof this._$AH=="function"?this._$AH.call(this.options?.host??this.element,e):this._$AH.handleEvent(e)}},wt=class{constructor(e,t,i){this.element=e,this.type=6,this._$AN=void 0,this._$AM=t,this.options=i}get _$AU(){return this._$AM._$AU}_$AI(e){P(this,e)}},xt=pe.litHtmlPolyfillSupport;xt?.(te,_e),(pe.litHtmlVersions??=[]).push("3.3.3");var Et=(e,t,i)=>{let s=i?.renderBefore??t,r=s._$litPart$;if(r===void 0){let a=i?.renderBefore??null;s._$litPart$=r=new _e(t.insertBefore(U(),a),a,void 0,i??{})}return r._$AI(e),r},fe=globalThis,E=class extends O{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){let e=super.createRenderRoot();return this.renderOptions.renderBefore??=e.firstChild,e}update(e){let t=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(e),this._$Do=Et(t,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return T}};E._$litElement$=!0,E.finalized=!0,fe.litElementHydrateSupport?.({LitElement:E});var $t=fe.litElementPolyfillSupport;$t?.({LitElement:E});(fe.litElementVersions??=[]).push("4.2.2");var R=e=>(t,i)=>{i!==void 0?i.addInitializer(()=>{customElements.define(e,t)}):customElements.define(e,t)},kt={attribute:!0,type:String,converter:G,reflect:!1,hasChanged:he},At=(e=kt,t,i)=>{let{kind:s,metadata:r}=i,a=globalThis.litPropertyMetadata.get(r);if(a===void 0&&globalThis.litPropertyMetadata.set(r,a=new Map),s==="setter"&&((e=Object.create(e)).wrapped=!0),a.set(i.name,e),s==="accessor"){let{name:n}=i;return{set(o){let l=t.get.call(this);t.set.call(this,o),this.requestUpdate(n,l,e,!0,o)},init(o){return o!==void 0&&this.C(n,void 0,e,o),o}}}if(s==="setter"){let{name:n}=i;return function(o){let l=this[n];t.call(this,o),this.requestUpdate(n,l,e,!0,o)}}throw Error("Unsupported decorator location: "+s)};function v(e){return(t,i)=>typeof i=="object"?At(e,t,i):((s,r,a)=>{let n=r.hasOwnProperty(a);return r.constructor.createProperty(a,s),n?Object.getOwnPropertyDescriptor(r,a):void 0})(e,t,i)}function g(e){return v({...e,state:!0,attribute:!1})}var Ct={CHILD:2},St=e=>(...t)=>({_$litDirective$:e,values:t}),Dt=class{constructor(e){}get _$AU(){return this._$AM._$AU}_$AT(e,t,i){this._$Ct=e,this._$AM=t,this._$Ci=i}_$AS(e,t){return this.update(e,t)}update(e,t){return this.render(...t)}},ie=class extends Dt{constructor(e){if(super(e),this.it=d,e.type!==Ct.CHILD)throw Error(this.constructor.directiveName+"() can only be used in child bindings")}render(e){if(e===d||e==null)return this._t=void 0,this.it=e;if(e===T)return e;if(typeof e!="string")throw Error(this.constructor.directiveName+"() called with a non-string value");if(e===this.it)return this._t;this.it=e;let t=[e];return t.raw=t,this._t={_$litType$:this.constructor.resultType,strings:t,values:[]}}};ie.directiveName="unsafeHTML",ie.resultType=1;var se=class extends ie{};se.directiveName="unsafeSVG",se.resultType=2;var Mt=St(se),Tt={"key-round":'<path d="M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1 0-4-4z"/><circle cx="16.5" cy="7.5" r=".5" fill="currentColor"/>',lock:'<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',"lock-open":'<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',phone:'<path d="M13.832 16.568a1 1 0 0 0 1.213-.303l.355-.465A2 2 0 0 1 17 15h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2A18 18 0 0 1 2 4a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v3a2 2 0 0 1-.8 1.6l-.468.351a1 1 0 0 0-.292 1.233 14 14 0 0 0 6.392 6.384"/>',"phone-off":'<path d="M10.1 13.9a14 14 0 0 0 3.732 2.668 1 1 0 0 0 1.213-.303l.355-.465A2 2 0 0 1 17 15h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2 18 18 0 0 1-12.728-5.272"/><path d="M22 2 2 22"/><path d="M4.76 13.582A18 18 0 0 1 2 4a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v3a2 2 0 0 1-.8 1.6l-.468.351a1 1 0 0 0-.292 1.233 14 14 0 0 0 .244.473"/>',mic:'<path d="M12 19v3"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><rect x="9" y="2" width="6" height="13" rx="3"/>',"mic-off":'<path d="M12 19v3"/><path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"/><path d="M16.95 16.95A7 7 0 0 1 5 12v-2"/><path d="M18.89 13.23A7 7 0 0 0 19 12v-2"/><path d="m2 2 20 20"/><path d="M9 9v3a3 3 0 0 0 5.12 2.12"/>',"volume-2":'<path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"/><path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.364 18.364a9 9 0 0 0 0-12.728"/>',"volume-x":'<path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"/><line x1="22" x2="16" y1="9" y2="15"/><line x1="16" x2="22" y1="9" y2="15"/>',x:'<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',timer:'<line x1="10" x2="14" y1="2" y2="2"/><line x1="12" x2="15" y1="14" y2="11"/><circle cx="12" cy="14" r="8"/>',"refresh-cw":'<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',"door-open":'<path d="M11 20H2"/><path d="M11 4.562v16.157a1 1 0 0 0 1.242.97L19 20V5.562a2 2 0 0 0-1.515-1.94l-4-1A2 2 0 0 0 11 4.561z"/><path d="M11 4H8a2 2 0 0 0-2 2v14"/><path d="M14 12h.01"/><path d="M22 20h-3"/>',"video-off":'<path d="M10.66 6H14a2 2 0 0 1 2 2v2.5l5.248-3.062A.5.5 0 0 1 22 7.87v8.196"/><path d="M16 16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h2"/><path d="m2 2 20 20"/>',"wifi-off":'<path d="M12 20h.01"/><path d="M8.5 16.429a5 5 0 0 1 7 0"/><path d="M5 12.859a10 10 0 0 1 5.17-2.69"/><path d="M19 12.859a10 10 0 0 0-2.007-1.523"/><path d="M2 8.82a15 15 0 0 1 4.177-2.643"/><path d="M22 8.82a15 15 0 0 0-11.288-3.764"/><path d="m2 2 20 20"/>',"circle-check":'<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',"chevron-right":'<path d="m9 18 6-6-6-6"/>',"bell-ring":'<path d="M10.268 21a2 2 0 0 0 3.464 0"/><path d="M22 8c0-2.3-.8-4.3-2-6"/><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"/><path d="M4 2C2.8 3.7 2 5.7 2 8"/>',"loader-circle":'<path d="M21 12a9 9 0 1 1-6.219-8.56"/>',"door-closed":'<path d="M10 12h.01"/><path d="M18 20V6a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v14"/><path d="M2 20h20"/>'},j=class extends E{constructor(){super(...arguments),this.name=""}render(){let e=Tt[this.name]??"";return u`<svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >${Mt(e)}</svg>`}};j.styles=A`
    :host {
      display: inline-flex;
      width: var(--eg-icon-size, 24px);
      height: var(--eg-icon-size, 24px);
      line-height: 0;
      flex: none;
    }
    svg {
      width: 100%;
      height: 100%;
      display: block;
    }
  `,c([v()],j.prototype,"name",2),j=c([R("eg-icon")],j);function Ge(e){return(e?.locale?.language??e?.language??"").toLowerCase().startsWith("en")?"en":"ru"}var Ke={status:{ringing:"Входящий вызов",connecting:"Соединение…",active:"Разговор",ended:"Вызов завершён",error:"Ошибка вызова"},compact:{call:"Вызов",talk:"Разговор",connecting:"Соединение…",ended:"Завершён",error:"Ошибка вызова"},nameFallback:"Домофон",minimize:"Свернуть",idle:{title:"Нет активного вызова",sub:"Видео появится при звонке в домофон"},action:{accept:"Принять",reject:"Отклонить",cancel:"Отменить",connecting:"Соединяем…",hangup:"Завершить",retry:"Повторить",close:"Закрыть",sound:"Звук",soundOff:"Звук выкл.",mic:"Микрофон",micNoAccess:"Нет доступа",micOn:"Включить микрофон",micOff:"Выключить микрофон"},micBanner:{no_https:{title:"Микрофон недоступен",sub:"Откройте Home Assistant по HTTPS, чтобы говорить в домофон."},denied:{title:"Доступ к микрофону запрещён",sub:"Разрешите микрофон для этого сайта в настройках браузера.",cta:"Повторить"},prompt:{title:"Нужен доступ к микрофону",sub:"Нажмите «Разрешить», чтобы вас было слышно.",cta:"Разрешить"}},stage:{cameraOff:{title:"Видео недоступно",sub:"Аудиовызов продолжается"},connectionLost:{title:"Соединение прервано",sub:"Пробуем восстановить…"},soundOffChip:"Звук выкл.",unmuteAria:"Включить звук",unmuteCta:"Нажмите, чтобы включить звук"},video:{noVideo:"Нет активного видео",cameraUnavailable:"Камера недоступна",loading:"Загрузка видео…",playerUnavailable:"Видеоплеер недоступен — обновите HA или установите advanced-camera-card"},open:{labelDefault:"Открыть дверь",opened:"Открыто",opening:"Открываю…",slide:"Открыть",hold:"Удерживайте, чтобы открыть",captionOpened:"Дверь открыта",captionError:"Не удалось открыть · Повторить",captionSlideHint:"Сдвиньте, чтобы открыть дверь",holdAriaSuffix:"— удерживайте"},serviceError:{answerFailed:"Не удалось ответить на вызов",hangupFailed:"Не удалось завершить вызов",dismiss:"Скрыть ошибку",reasons:{answer_failed:"Вызов не принят: голосовая связь с домофоном не поднялась. Попробуйте ещё раз или ответьте в приложении оператора.",call_already_active:"Разговор с домофоном уже идёт.",call_ended_during_answer:"Вызов завершился раньше, чем его успели принять: посетитель повесил трубку или ответили на другом устройстве.",no_active_call:"Сейчас нет входящего вызова домофона — отвечать и завершать нечего.",integration_not_loaded:"Интеграция «Дом.ру и Электронный город» сейчас не загружена."}}},Bt={status:{ringing:"Incoming call",connecting:"Connecting…",active:"In call",ended:"Call ended",error:"Call error"},compact:{call:"Call",talk:"In call",connecting:"Connecting…",ended:"Ended",error:"Call error"},nameFallback:"Intercom",minimize:"Minimize",idle:{title:"No active call",sub:"Video appears when someone calls"},action:{accept:"Answer",reject:"Decline",cancel:"Cancel",connecting:"Connecting…",hangup:"Hang up",retry:"Retry",close:"Close",sound:"Sound",soundOff:"Sound off",mic:"Mic",micNoAccess:"No access",micOn:"Turn microphone on",micOff:"Turn microphone off"},micBanner:{no_https:{title:"Microphone unavailable",sub:"Open Home Assistant over HTTPS to talk to the intercom."},denied:{title:"Microphone blocked",sub:"Allow the microphone for this site in your browser settings.",cta:"Retry"},prompt:{title:"Microphone access needed",sub:"Tap “Allow” so you can be heard.",cta:"Allow"}},stage:{cameraOff:{title:"Video unavailable",sub:"Audio call continues"},connectionLost:{title:"Connection lost",sub:"Trying to reconnect…"},soundOffChip:"Sound off",unmuteAria:"Turn sound on",unmuteCta:"Tap to turn on sound"},video:{noVideo:"No active video",cameraUnavailable:"Camera unavailable",loading:"Loading video…",playerUnavailable:"Video player unavailable — update HA or install advanced-camera-card"},open:{labelDefault:"Open door",opened:"Opened",opening:"Opening…",slide:"Open",hold:"Hold to open",captionOpened:"Door opened",captionError:"Couldn’t open · Retry",captionSlideHint:"Slide to open the door",holdAriaSuffix:"— hold"},serviceError:{answerFailed:"Couldn’t answer the call",hangupFailed:"Couldn’t hang up the call",dismiss:"Dismiss error",reasons:{answer_failed:"The intercom call was not answered: the voice link with the intercom did not come up. Try again or answer in the operator app.",call_already_active:"A conversation with the intercom is already in progress.",call_ended_during_answer:"The call ended before it could be answered: the visitor hung up or the call was answered on another device.",no_active_call:"No incoming intercom call right now — there is nothing to answer or hang up.",integration_not_loaded:"The Dom.ru and Elektronny Gorod integration is not loaded right now."}}},Ot={ru:Ke,en:Bt};function _(e){return Ot[e]??Ke}var Pt={ru:{title:"События",event:{call_accepted:"Домофон: принят звонок",call_missed:"Домофон: пропущен звонок",key_activated:"Открытие ключом"},empty:"Событий пока нет",unavailable:"Не удалось загрузить историю",retry:"Повторить",refresh:"Обновить",more:"Показать ещё",loading:"Загрузка истории…",devices:"Устройства",allDevices:"Все устройства"},en:{title:"Events",event:{call_accepted:"Intercom: answered call",call_missed:"Intercom: missed call",key_activated:"Opened with key"},empty:"No events yet",unavailable:"Unable to load history",retry:"Retry",refresh:"Refresh",more:"Show more",loading:"Loading history…",devices:"Devices",allDevices:"All devices"}},Rt=new Set(["call_accepted","call_missed","key_activated"]);function ve(e){return typeof e=="object"&&e!==null&&!Array.isArray(e)}function Ft(e){return typeof e=="string"&&Rt.has(e)}function z(e){return typeof e=="string"?e:""}function Lt(e){return typeof e=="string"?e.trim():""}function zt(e){return typeof e.event_id!="string"||e.event_id.length===0||!Ft(e.event_type)||typeof e.occurred_at!="number"||!Number.isFinite(e.occurred_at)?null:{event_id:e.event_id,event_type:e.event_type,occurred_at:e.occurred_at}}function Ut(e,t,i){if(!ve(e))return null;let s=zt(e);if(!s)return null;let r=z(e.place_id),a=z(e.source_id),n=z(e.source_name)||i,o=Lt(e.key_name);return{...s,feed_id:t,feed_name:i,source_key:r&&a?`${t}:${r}:${a}`:t,source_name:n,...o?{key_name:o}:{}}}function Ht(e){let t=ve(e)?e:{},i=z(t.entity_id),s=z(t.source_name),r=Array.isArray(t.events)?t.events:[],a=[];for(let n of r){let o=Ut(n,i,s);o&&a.push(o)}return{entity_id:i,source_name:s,events:a,page:Number.isInteger(t.page)&&Number(t.page)>=0?Number(t.page):0,last:t.last===!0}}async function It(e,t,i){let s=await e.callWS({type:"elektronny_gorod/history",entity_id:t,page:i}),r=Ht(s);if(r.entity_id!==t)throw new Error("History response entity does not match the request");return r}function re(e,t){let i=new Map;for(let s of[...e,...t])i.set(`${s.feed_id}:${s.event_id}`,s);return[...i.values()].sort((s,r)=>r.occurred_at-s.occurred_at)}function Nt(e,t,i){let s=new Set(i);return re(e.filter(r=>!s.has(r.feed_id)),t)}function Me(e,t=!1){let i=new Map;for(let s of e){let r=s.source_name||s.feed_name,a=t&&s.feed_name&&s.feed_name!==r?`${r} · ${s.feed_name}`:r;s.source_key&&a&&i.set(s.source_key,{key:s.source_key,label:a})}return[...i.values()].sort((s,r)=>s.label.localeCompare(r.label,"ru"))}function jt(e,t){return t?e.filter(i=>i.source_key===t):[...e]}function Vt(e,t,i){return e.flatMap(s=>{if(i)return[{entityId:s,page:0}];let r=t.get(s);return r?.last?[]:[{entityId:s,page:r?r.page+1:0}]})}function qt(e,t,i){let s=new Intl.DateTimeFormat("en-CA",{year:"numeric",month:"2-digit",day:"2-digit",timeZone:i}),r=new Intl.DateTimeFormat(t==="en"?"en-US":"ru-RU",{weekday:"long",day:"numeric",month:"long",timeZone:i}),a=new Map;for(let n of[...e].sort((o,l)=>l.occurred_at-o.occurred_at)){let o=new Date(n.occurred_at*1e3),l=s.format(o),m=a.get(l)??{key:l,label:r.format(o),events:[]};m.events.push(n),a.set(l,m)}return[...a.values()]}function Wt(e,t,i){return new Intl.DateTimeFormat(t==="en"?"en-US":"ru-RU",{hour:"2-digit",minute:"2-digit",timeZone:i}).format(new Date(e*1e3))}function Gt(e){if(!ve(e))throw new Error("eg-event-history-card: укажите 'entity' или 'entities'");let t=[...typeof e.entity=="string"&&e.entity?[e.entity]:[],...Array.isArray(e.entities)?e.entities:[]],i=[...new Set(t)];if(!i.length)throw new Error("eg-event-history-card: укажите 'entity' или 'entities'");if(i.some(s=>typeof s!="string"||!s.startsWith("event.")))throw new Error("eg-event-history-card: все 'entity' должны быть event-сущностями");return{entities:i,...typeof e.title=="string"&&e.title?{title:e.title}:{}}}function Q(e){return Pt[e]}var X=A`
  :host {
    --eg-primary: var(--primary-color, #03a9f4);
    --eg-success: var(--success-color, #4caf50);
    --eg-error: var(--error-color, #ef5350);
    --eg-warning: var(--warning-color, #ffb300);
    --eg-text: var(--primary-text-color, #e8e8e8);
    --eg-text-2: var(--secondary-text-color, #a6a6a6);
    --eg-text-3: var(--disabled-text-color, #787878);
    --eg-elevated: var(--secondary-background-color, #2a2a2a);
    --eg-card: var(--ha-card-background, var(--card-background-color, #1c1c1c));
    --eg-divider: var(--divider-color, #2e2e2e);
    --eg-on-fill: var(--text-primary-color, #ffffff);
    --eg-scrim: rgba(0, 0, 0, 0.72);
    --eg-r-card: 16px;
    --eg-r-md: 12px;
    --eg-r-full: 999px;
    --eg-mono: "Roboto Mono", ui-monospace, monospace;
    /* Тинты бейджей/баннеров = роль-цвет @ ~18% (эквивалент alpha 2E/1A из макета). */
    --eg-primary-bg: color-mix(in srgb, var(--eg-primary) 18%, transparent);
    --eg-success-bg: color-mix(in srgb, var(--eg-success) 18%, transparent);
    --eg-error-bg: color-mix(in srgb, var(--eg-error) 18%, transparent);
    --eg-warning-bg: color-mix(in srgb, var(--eg-warning) 18%, transparent);
  }
`,Kt={idle:"var(--eg-text-2)",ringing:"var(--eg-warning)",connecting:"var(--eg-primary)",active:"var(--eg-success)",ended:"var(--eg-text-2)",error:"var(--eg-error)"};function Te(e){return Kt[e]??"var(--eg-text-2)"}var Zt=[X,A`
    :host {
      display: block;
      container-type: inline-size;
    }
    ha-card {
      overflow: hidden;
      color: var(--eg-text);
      background: var(--eg-card);
      border-radius: var(--eg-r-card);
    }
    header {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 20px 20px 12px;
    }
    h2 {
      flex: 1;
      min-width: 0;
      margin: 0;
      font-size: 24px;
      line-height: 1.2;
      font-weight: 600;
    }
    button {
      min-height: 44px;
      border: 0;
      border-radius: var(--eg-r-full);
      color: var(--eg-text);
      background: transparent;
      font: inherit;
      cursor: pointer;
    }
    button:focus-visible {
      outline: 2px solid var(--eg-primary);
      outline-offset: 2px;
    }
    button:disabled {
      opacity: 0.55;
      cursor: default;
    }
    .refresh {
      display: inline-grid;
      width: 44px;
      place-items: center;
    }
    .refresh:hover,
    .refresh:active {
      background: var(--eg-elevated);
    }
    .refresh eg-icon {
      --eg-icon-size: 20px;
    }
    .content {
      padding: 0 16px 16px;
    }
    .filters {
      display: flex;
      gap: 8px;
      overflow-x: auto;
      padding: 0 0 4px;
      scrollbar-width: thin;
    }
    .chip {
      min-height: 36px;
      padding: 0 14px;
      flex: none;
      color: var(--eg-text-2);
      background: var(--eg-elevated);
      font-size: 13px;
      font-weight: 600;
      white-space: nowrap;
    }
    .chip.active {
      color: var(--eg-primary);
      background: var(--eg-primary-bg);
    }
    section + section {
      margin-top: 20px;
    }
    h3 {
      margin: 14px 4px 8px;
      color: var(--eg-text-2);
      font-size: 14px;
      line-height: 1.4;
      font-weight: 600;
      text-transform: capitalize;
    }
    .events {
      overflow: hidden;
      margin: 0;
      padding: 0;
      border: 1px solid var(--eg-divider);
      border-radius: var(--eg-r-md);
      list-style: none;
    }
    .event {
      display: grid;
      grid-template-columns: 44px minmax(0, 1fr) auto;
      align-items: center;
      gap: 12px;
      min-height: 72px;
      padding: 8px 12px;
      box-sizing: border-box;
    }
    .event + .event {
      border-top: 1px solid var(--eg-divider);
    }
    .event-icon {
      display: grid;
      width: 44px;
      height: 44px;
      place-items: center;
      border-radius: var(--eg-r-md);
      color: var(--eg-success);
      background: var(--eg-success-bg);
    }
    .event.missed .event-icon {
      color: var(--eg-error);
      background: var(--eg-error-bg);
    }
    .event.key .event-icon {
      color: var(--eg-primary);
      background: var(--eg-primary-bg);
    }
    .event-icon eg-icon {
      --eg-icon-size: 22px;
    }
    .event-copy {
      display: flex;
      min-width: 0;
      flex-direction: column;
      gap: 3px;
    }
    .event-title {
      overflow: hidden;
      font-size: 15px;
      line-height: 1.3;
      font-weight: 600;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .source {
      overflow: hidden;
      color: var(--eg-text-2);
      font-size: 13px;
      line-height: 1.3;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    time {
      color: var(--eg-text-2);
      font-size: 13px;
      font-variant-numeric: tabular-nums;
    }
    .state {
      display: grid;
      min-height: 144px;
      padding: 20px;
      place-items: center;
      color: var(--eg-text-2);
      text-align: center;
    }
    .state.error {
      gap: 8px;
      color: var(--eg-error);
    }
    .retry,
    .more {
      padding: 0 18px;
      color: var(--eg-primary);
      background: var(--eg-primary-bg);
      font-weight: 600;
    }
    footer {
      display: flex;
      padding-top: 16px;
      justify-content: center;
    }
    .inline-error {
      margin: 12px 4px 0;
      color: var(--eg-error);
      font-size: 13px;
      text-align: center;
    }
    .spin {
      animation: spin 900ms linear infinite;
    }
    .skeleton {
      width: 100%;
    }
    .skeleton-line {
      height: 64px;
      border-radius: var(--eg-r-md);
      background: var(--eg-elevated);
      animation: pulse 1.4s ease-in-out infinite alternate;
    }
    .skeleton-line + .skeleton-line {
      margin-top: 8px;
    }
    @container (min-width: 640px) {
      .content {
        padding-right: 20px;
        padding-left: 20px;
      }
      .event {
        min-height: 76px;
        padding-right: 16px;
        padding-left: 16px;
      }
    }
    @keyframes spin {
      to { transform: rotate(360deg); }
    }
    @keyframes pulse {
      to { opacity: 0.55; }
    }
    @media (prefers-reduced-motion: reduce) {
      .spin,
      .skeleton-line { animation: none; }
    }
  `],Yt={call_accepted:{cls:"accepted",icon:"phone"},call_missed:{cls:"missed",icon:"phone-off"},key_activated:{cls:"key",icon:"key-round"}},w=class extends E{constructor(){super(...arguments),this._events=[],this._selectedSource="",this._loading=!1,this._loaded=!1,this._error="",this._loadedEntitiesKey="",this._feedStates=new Map,this._refresh=()=>{this._loading||this._loadPages(!0)},this._more=()=>{!this._loading&&!this._allLast&&this._loadPages(!1)}}setConfig(e){this._config=Gt(e)}getCardSize(){return 5}static getStubConfig(){return{entities:["event.account_123456_place_7890_event_history"]}}updated(e){if(!e.has("hass")&&!e.has("_config"))return;let t=this._config?.entities,i=t?.join("\0")??"";!this.hass||!t?.length||i===this._loadedEntitiesKey||(this._loadedEntitiesKey=i,this._events=[],this._selectedSource="",this._feedStates=new Map,this._loaded=!1,this._loadPages(!0))}get _lang(){return Ge(this.hass)}get _allLast(){let e=this._config?.entities??[];return e.length>0&&e.every(t=>this._feedStates.get(t)?.last===!0)}async _loadPages(e){let t=this.hass,i=this._config?.entities;if(!t||!i?.length)return;let s=i.join("\0"),r=Vt(i,this._feedStates,e);if(r.length){this._loading=!0,this._error="";try{let a=await Promise.allSettled(r.map(({entityId:p,page:h})=>It(t,p,h)));if(this._loadedEntitiesKey!==s)return;let n=[],o=!1,l=!1,m=[];if(a.forEach((p,h)=>{if(p.status==="rejected"){o=!0;return}l=!0,n=re(n,p.value.events);let b=r[h]?.entityId;b&&(m.push(b),this._feedStates.set(b,{page:p.value.page,last:p.value.last}))}),l){this._events=e?Nt(this._events,n,m):re(this._events,n);let p=Me(this._events,i.length>1);this._selectedSource&&!p.some(h=>h.key===this._selectedSource)&&(this._selectedSource="")}o&&(this._error=Q(this._lang).unavailable),this._loaded=!0}catch{this._loadedEntitiesKey===s&&(this._error=Q(this._lang).unavailable)}finally{this._loadedEntitiesKey===s&&(this._loading=!1,this._loaded=!0)}}}render(){let e=Q(this._lang),t=Me(this._events,(this._config?.entities.length??0)>1),i=jt(this._events,this._selectedSource),s=qt(i,this._lang);return u`
      <ha-card>
        <header>
          <h2>${this._config?.title??e.title}</h2>
          <button
            class="refresh"
            aria-label=${e.refresh}
            title=${e.refresh}
            ?disabled=${this._loading}
            @click=${this._refresh}
          ><eg-icon class=${this._loading?"spin":""} name="refresh-cw"></eg-icon></button>
        </header>
        <div class="content" aria-live="polite">
          ${t.length>1?this._renderFilters(t,e):d}
          ${this._renderBody(s,e,t)}
          ${this._loaded&&this._error?u`<p class="inline-error" role="alert">${this._error}</p>`:d}
          ${this._loaded&&!this._allLast?u`<footer><button class="more" ?disabled=${this._loading} @click=${this._more}>
                ${this._loading?e.loading:e.more}
              </button></footer>`:d}
        </div>
      </ha-card>
    `}_renderBody(e,t,i){return!this._loaded&&this._loading?u`<div class="state" role="status" aria-label=${t.loading}>
        <div class="skeleton"><div class="skeleton-line"></div><div class="skeleton-line"></div></div>
      </div>`:!this._events.length&&this._error?u`<div class="state error" role="alert">
        <span>${this._error}</span>
        <button class="retry" @click=${this._refresh}>${t.retry}</button>
      </div>`:e.length?u`${e.map(s=>u`
      <section aria-labelledby="day-${s.key}">
        <h3 id="day-${s.key}">${s.label}</h3>
        <ul class="events">
          ${s.events.map(r=>this._renderEvent(r,t,i))}
        </ul>
      </section>
    `)}`:u`<div class="state">${t.empty}</div>`}_renderEvent(e,t,i){let{cls:s,icon:r}=Yt[e.event_type],a=new Date(e.occurred_at*1e3),n=i.find(l=>l.key===e.source_key)?.label??e.source_name,o=e.event_type==="key_activated"&&e.key_name?`${t.event.key_activated}: ${e.key_name}`:t.event[e.event_type];return u`<li class="event ${s}">
      <span class="event-icon"><eg-icon name=${r}></eg-icon></span>
      <span class="event-copy">
        <span class="event-title">${o}</span>
        ${n?u`<span class="source">${n}</span>`:d}
      </span>
      <time datetime=${a.toISOString()}>${Wt(e.occurred_at,this._lang)}</time>
    </li>`}_renderFilters(e,t){return u`<div class="filters" aria-label=${t.devices}>
      <button
        class="chip ${this._selectedSource?"":"active"}"
        aria-pressed=${this._selectedSource?"false":"true"}
        @click=${()=>{this._selectedSource=""}}
      >${t.allDevices}</button>
      ${e.map(i=>u`<button
        class="chip ${this._selectedSource===i.key?"active":""}"
        aria-pressed=${this._selectedSource===i.key?"true":"false"}
        @click=${()=>{this._selectedSource=i.key}}
      >${i.label}</button>`)}
    </div>`}};w.styles=Zt,c([v({attribute:!1})],w.prototype,"hass",2),c([g()],w.prototype,"_config",2),c([g()],w.prototype,"_events",2),c([g()],w.prototype,"_selectedSource",2),c([g()],w.prototype,"_loading",2),c([g()],w.prototype,"_loaded",2),c([g()],w.prototype,"_error",2),w=c([R("eg-event-history-card")],w);var Xt=new Set(["idle","ringing","connecting","active","ended","error"]);function Jt(e){return e&&Xt.has(e)?e:"idle"}var B={visible:!1,video:"none",actions:[],showOpen:!1,showTimer:!1,showAnswerWindow:!1,busy:!1,isError:!1};function Qt(e){switch(e){case"ringing":return{...B,visible:!0,video:"doorbell",actions:["reject","accept"],showOpen:!0,showAnswerWindow:!0};case"connecting":return{...B,visible:!0,video:"doorbell",actions:["cancel","connecting"],showOpen:!0,busy:!0};case"active":return{...B,visible:!0,video:"call",actions:["mic","sound","hangup"],showOpen:!0,showTimer:!0};case"error":return{...B,visible:!0,video:"none",actions:["retry","hangup"],showOpen:!0,isError:!0};case"ended":return{...B,visible:!0,video:"call",actions:["close"],showOpen:!0};default:return{...B}}}function ei(e,t){if(e==="call")return t.camera;if(e==="doorbell")return t.doorbell_camera??t.camera}function ti(e){try{let t=e.getVideoPlaybackQuality?.();return typeof t?.totalVideoFrames=="number"?t.totalVideoFrames:void 0}catch{return}}var ii=2,si=1e3;function ri(e){let t=e&&typeof e=="object"&&"name"in e?e.name:void 0;return typeof t=="string"&&/^[A-Za-z]{1,40}$/.test(t)?t:"Error"}function Ze(e){if(e.querySelector("img"))return!0;for(let t of e.querySelectorAll("*"))if(t.shadowRoot&&Ze(t.shadowRoot))return!0;return!1}function me(e){let t=[...e.querySelectorAll("video")];for(let i of e.querySelectorAll("*"))i.shadowRoot&&t.push(...me(i.shadowRoot));return t}var ai=class{constructor(e=()=>{}){this._onEvent=e,this._last=new WeakMap}tick(e){let t=!1;for(let i of e){if(i.paused&&i.readyState>=ii){i.muted=!0,this._onEvent("play_nudge");let a=n=>this._onEvent(`play_err_${ri(n)}`);try{let n=i.play();n&&typeof n.catch=="function"&&n.catch(a)}catch(n){a(n)}}let s=this._last.get(i),r=ti(i);this._last.set(i,{t:i.currentTime,f:r}),!(i.paused||s===void 0)&&(r!==void 0&&s.f!==void 0&&(r>0||s.f>0)?r>s.f:i.currentTime>s.t)&&(t=!0)}return t}reset(){this._last=new WeakMap}},S=class extends E{constructor(){super(...arguments),this.uiLang="ru",this._provider="pending",this._watch=new ai(e=>this.dispatchEvent(new CustomEvent("video-diag",{detail:{name:e},bubbles:!0,composed:!0}))),this._live=!1,this._measurable=!0}connectedCallback(){super.connectedCallback(),this._resolveProvider(),this._watchTimer=window.setInterval(()=>this._checkVideo(),si)}disconnectedCallback(){super.disconnectedCallback(),this._watchTimer&&clearInterval(this._watchTimer),this._watchTimer=void 0,this._setLive(!1,!0)}_checkVideo(){let e=this._provider==="ha"||this._provider==="webrtc",t=me(this.renderRoot),i=t.length>0||!Ze(this.renderRoot);this._setLive(e&&this._watch.tick(t),i)}_setLive(e,t){e===this._live&&t===this._measurable||(this._live=e,this._measurable=t,this.dispatchEvent(new CustomEvent("video-live",{detail:{live:e,measurable:t},bubbles:!0,composed:!0})))}async _resolveProvider(){if(customElements.get("ha-camera-stream")){this._provider="ha";return}try{await window.loadCardHelpers?.()}catch{}customElements.get("ha-camera-stream")?this._provider="ha":customElements.get("webrtc-camera")?this._provider="webrtc":this._provider="none"}updated(e){e.has("entity")&&(this._watch.reset(),this._setLive(!1,!0)),this._provider==="webrtc"&&this._syncWebrtc(e)}_syncWebrtc(e){let t=this.renderRoot.querySelector("#webrtc-host");if(!(!t||!this.entity||!this.hass))if(e.has("entity")||e.has("_provider")||!this._webrtcEl){t.replaceChildren();let i=document.createElement("webrtc-camera");i.setConfig({entity:this.entity,muted:!0}),i.hass=this.hass,t.appendChild(i),this._webrtcEl=i}else this._webrtcEl.hass=this.hass}render(){let e=_(this.uiLang).video;if(!this.entity||!this.hass)return this._frame("video-off",e.noVideo);let t=this.hass.states[this.entity];if(!t)return this._frame("video-off",e.cameraUnavailable);switch(this._provider){case"pending":return this._frame("video-off",e.loading);case"ha":return u`
          <ha-camera-stream
            .hass=${this.hass}
            .stateObj=${t}
            .muted=${!0}
          ></ha-camera-stream>
        `;case"webrtc":return u`<div id="webrtc-host"></div>`;default:return this._frame("video-off",e.playerUnavailable)}}_frame(e,t){return u`
      <div class="frame" role="img" aria-label=${t}>
        <eg-icon name=${e}></eg-icon>
        <span>${t}</span>
      </div>
      ${d}
    `}};S.styles=A`
    :host {
      display: block;
      width: 100%;
      height: 100%;
    }
    ha-camera-stream,
    #webrtc-host {
      display: block;
      width: 100%;
      height: 100%;
    }
    /* реальный плеер заполняет область (object-fit самого видео — по потоку) */
    .frame {
      width: 100%;
      height: 100%;
      background: var(--secondary-background-color);
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 6px;
      color: var(--secondary-text-color);
      text-align: center;
      padding: 8px;
      box-sizing: border-box;
    }
    .frame eg-icon {
      --eg-icon-size: 40px;
    }
    .frame span {
      font-size: 0.85rem;
    }
  `,c([v({attribute:!1})],S.prototype,"hass",2),c([v()],S.prototype,"entity",2),c([v()],S.prototype,"uiLang",2),c([g()],S.prototype,"_provider",2),S=c([R("eg-call-video")],S);var ni=2;function oi(e){let t=e?.attributes?.supported_features;return typeof t=="number"&&(t&ni)!==0}function ui(e){return e?.attributes?.video_unavailable===!0}function li(e){return e.ended?"ended":e.isError?"connection_lost":!e.cam||e.cam.state==="unavailable"?"camera_off":e.callCamera&&!oi(e.cam)?e.answered&&!ui(e.cam)?"video_pending":"camera_off":"live"}function ae(e){switch(e){case"video_pending":return"placeholder-pending";case"camera_off":return"placeholder-camera";case"connection_lost":return"placeholder-connection";case"ended":return"dimmed";default:return"video"}}function ci(e){return ae(e)==="video"}var y=class extends E{constructor(){super(...arguments),this.live=!1,this.soundOff=!1,this.stageState="live",this.audioBlocked=!1,this.uiLang="ru",this._videoLive=!1,this._videoMeasurable=!0,this._unmute=()=>{this.dispatchEvent(new CustomEvent("unmute",{bubbles:!0,composed:!0}))},this._onVideoLive=e=>{this._videoLive=e.detail.live,this._videoMeasurable=e.detail.measurable!==!1}}willUpdate(e){(e.has("entity")||ae(this.stageState)!=="video")&&(this._videoLive=!1,this._videoMeasurable=!0)}render(){let e=_(this.uiLang),t=ae(this.stageState);return t==="placeholder-pending"?u`${this._placeholder("loader-circle","muted",_(this.uiLang).video.loading,"")}${this._audioCta()}`:t==="placeholder-camera"?u`${this._placeholder("video-off","muted",e.stage.cameraOff.title,e.stage.cameraOff.sub)}${this._audioCta()}`:t==="placeholder-connection"?u`${this._placeholder("wifi-off","err",e.stage.connectionLost.title,e.stage.connectionLost.sub)}${this._audioCta()}`:u`
      ${t==="video"?u`<eg-call-video
            .hass=${this.hass}
            .uiLang=${this.uiLang}
            .entity=${this.entity}
            @video-live=${this._onVideoLive}
          ></eg-call-video>`:u`<div class="dim" aria-hidden="true"></div>`}
      <div class="top">
        ${this.live&&this._videoLive?u`<span class="live"><span class="live-dot" aria-hidden="true"></span>LIVE</span>`:this.live&&this._videoMeasurable?u`<span class="chip pending"><eg-icon class="spin" name="loader-circle"></eg-icon>${e.video.loading}</span>`:d}
        ${this.soundOff?u`<span class="chip"><eg-icon name="volume-x"></eg-icon>${e.stage.soundOffChip}</span>`:d}
      </div>
      ${this._audioCta()}
    `}_audioCta(){if(!this.audioBlocked)return d;let e=_(this.uiLang);return u`
      <button class="tap" @click=${this._unmute} aria-label=${e.stage.unmuteAria}></button>
      <span class="cta" aria-hidden="true">
        <eg-icon name="volume-x"></eg-icon>${e.stage.unmuteCta}
      </span>
    `}_placeholder(e,t,i,s){return u`
      <div class="fallback ${t}" role="img" aria-label=${i}>
        <eg-icon name=${e}></eg-icon>
        <span class="fb-title">${i}</span>
        ${s?u`<span class="fb-sub">${s}</span>`:d}
      </div>
    `}};y.styles=[X,A`
      :host {
        position: absolute;
        inset: 0;
        display: block;
      }
      eg-call-video {
        position: absolute;
        inset: 0;
      }
      .dim {
        position: absolute;
        inset: 0;
        background: rgba(0, 0, 0, 0.5);
      }
      /* верхний ряд оверлеев: LIVE (слева) + чип звука (справа) */
      .top {
        position: absolute;
        top: calc(12px * var(--eg-scale, 1));
        left: calc(12px * var(--eg-scale, 1));
        right: calc(12px * var(--eg-scale, 1));
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        pointer-events: none;
      }
      .live {
        display: inline-flex;
        align-items: center;
        gap: calc(6px * var(--eg-scale, 1));
        padding: calc(3px * var(--eg-scale, 1)) calc(9px * var(--eg-scale, 1));
        border-radius: var(--eg-r-full);
        background: rgba(211, 47, 47, 0.88);
        color: #fff;
        font-size: calc(10px * var(--eg-scale, 1));
        font-weight: 600;
        letter-spacing: 0.04em;
      }
      .live-dot {
        width: calc(6px * var(--eg-scale, 1));
        height: calc(6px * var(--eg-scale, 1));
        border-radius: 50%;
        background: #fff;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: calc(6px * var(--eg-scale, 1));
        padding: calc(5px * var(--eg-scale, 1)) calc(10px * var(--eg-scale, 1));
        border-radius: var(--eg-r-full);
        background: rgba(0, 0, 0, 0.63);
        color: #fff;
        font-size: calc(11px * var(--eg-scale, 1));
      }
      .chip eg-icon {
        --eg-icon-size: calc(14px * var(--eg-scale, 1));
      }
      .chip .spin {
        animation: eg-stage-spin 1s linear infinite;
      }
      @keyframes eg-stage-spin {
        to {
          transform: rotate(360deg);
        }
      }
      @media (prefers-reduced-motion: reduce) {
        .chip .spin {
          animation: none;
        }
      }
      /* CTA «включить звук» + прозрачный tap-слой поверх всего видео */
      .tap {
        position: absolute;
        inset: 0;
        border: none;
        background: transparent;
        cursor: pointer;
        z-index: 2;
      }
      /* CTA — в НИЖНЕЙ части видео (не перекрывает лицо звонящего), UX §8/§13 */
      .cta {
        position: absolute;
        left: 50%;
        bottom: calc(16px * var(--eg-scale, 1));
        transform: translateX(-50%);
        display: inline-flex;
        align-items: center;
        gap: calc(8px * var(--eg-scale, 1));
        padding: calc(10px * var(--eg-scale, 1)) calc(18px * var(--eg-scale, 1));
        border-radius: var(--eg-r-full);
        background: var(--eg-scrim);
        color: #fff;
        font-size: calc(13px * var(--eg-scale, 1));
        font-weight: 500;
        white-space: nowrap;
        z-index: 3;
        pointer-events: none;
      }
      .cta eg-icon {
        --eg-icon-size: calc(18px * var(--eg-scale, 1));
      }
      /* плейсхолдеры (камера недоступна / связь прервана) */
      .fallback {
        position: absolute;
        inset: 0;
        background: var(--eg-card);
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: calc(6px * var(--eg-scale, 1));
        text-align: center;
        padding: calc(12px * var(--eg-scale, 1));
        box-sizing: border-box;
      }
      .fallback eg-icon {
        --eg-icon-size: calc(36px * var(--eg-scale, 1));
        color: var(--eg-text-3);
      }
      .fallback.err eg-icon {
        color: var(--eg-error);
      }
      .fb-title {
        font-size: calc(15px * var(--eg-scale, 1));
        color: var(--eg-text);
      }
      .fb-sub {
        font-size: calc(12px * var(--eg-scale, 1));
        color: var(--eg-text-2);
      }
    `],c([v({attribute:!1})],y.prototype,"hass",2),c([v()],y.prototype,"entity",2),c([v({type:Boolean})],y.prototype,"live",2),c([v({type:Boolean})],y.prototype,"soundOff",2),c([v()],y.prototype,"stageState",2),c([v({type:Boolean})],y.prototype,"audioBlocked",2),c([v()],y.prototype,"uiLang",2),c([g()],y.prototype,"_videoLive",2),c([g()],y.prototype,"_videoMeasurable",2),y=c([R("eg-call-stage")],y);function Ye(e){return e<0?0:e>1?1:e}function di(e,t,i,s){let r=Math.max(1,i-s);return Ye((e-t-s/2)/r)}function hi(e,t){return Ye(e/Math.max(1,t))}var pi=.92,gi=800,Be=68,x=class extends E{constructor(){super(...arguments),this.mode="hold",this.disabled=!1,this.label="",this.uiLang="ru",this.status="idle",this._progress=0,this._arming=!1,this._raf=0,this._holdStart=0,this._trackRect=null,this._knobW=Be,this._holdTick=()=>{if(this._progress=hi(performance.now()-this._holdStart,gi),this._progress>=1){this._commit();return}this._raf=requestAnimationFrame(this._holdTick)},this._onHoldDown=e=>{this.disabled||(e.target.setPointerCapture?.(e.pointerId),this._arming=!0,this._holdStart=performance.now(),this._raf=requestAnimationFrame(this._holdTick))},this._onHoldUp=()=>{this._progress<1&&this._reset()},this._onSlideDown=e=>{if(this.disabled)return;let t=e.currentTarget.closest(".track");this._trackRect=t?.getBoundingClientRect()??null;let i=t?.querySelector(".knob");this._knobW=i?.getBoundingClientRect().width||Be,e.target.setPointerCapture?.(e.pointerId),this._arming=!0},this._onSlideMove=e=>{!this._arming||!this._trackRect||(this._progress=di(e.clientX,this._trackRect.left,this._trackRect.width,this._knobW))},this._onSlideUp=()=>{this._progress>=pi?this._commit():this._reset()},this._onTap=()=>{this.disabled||this._fireOpen()}}get _ariaLabel(){return this.label||_(this.uiLang).open.labelDefault}disconnectedCallback(){super.disconnectedCallback(),this._reset()}updated(e){e.has("status")&&(this.status==="idle"||this.status==="error")&&(this._progress=0)}_fireOpen(){this.dispatchEvent(new CustomEvent("open",{bubbles:!0,composed:!0}))}_reset(){this._raf&&cancelAnimationFrame(this._raf),this._raf=0,this._arming=!1,this._progress=0,this._trackRect=null}_commit(){this._raf&&cancelAnimationFrame(this._raf),this._raf=0,this._arming=!1,this._progress=1,this._trackRect=null,this._fireOpen()}render(){let e=this.mode==="tap"?this._renderTap():this.mode==="slide"?this._renderSlide():this._renderHold();return u`
      <div class="wrap" style="--eg-prog:${this._vp()}">
        ${e}
        ${this._caption()}
      </div>
    `}_caption(){let e=_(this.uiLang).open,t="",i="";return this.status==="opened"?(t=e.captionOpened,i="st-opened"):this.status==="error"?(t=e.captionError,i="st-error"):this.status==="opening"?t="":this.mode==="slide"&&(t=e.captionSlideHint),u`<span class="caption ${i}">${t||u`&nbsp;`}</span>`}_labelText(){let e=_(this.uiLang).open;return this.status==="opened"?e.opened:this.status==="opening"?e.opening:this.mode==="slide"?e.slide:e.hold}_barIcon(){return this.status==="opening"?"loader-circle":this.status==="opened"?"lock-open":"key-round"}_knobIcon(){return this.status==="opening"?"loader-circle":"key-round"}_vp(){return this.status==="opening"||this.status==="opened"?1:this._progress}_statusClass(){return this.status==="opened"?"st-opened":this.status==="opening"?"st-opening":this.status==="error"?"st-error":""}_renderTap(){return u`
      <button class="pill tap ${this._statusClass()}" ?disabled=${this.disabled} @click=${this._onTap}
              aria-label=${this._ariaLabel}>
        <div class="fill"></div>
        <span class="content"><eg-icon name=${this._barIcon()}></eg-icon>${this._labelText()}</span>
      </button>
    `}_renderHold(){return u`
      <button
        class="pill hold ${this._arming?"arming":""} ${this._statusClass()}"
        ?disabled=${this.disabled}
        aria-label="${this._ariaLabel} ${_(this.uiLang).open.holdAriaSuffix}"
        @pointerdown=${this._onHoldDown}
        @pointerup=${this._onHoldUp}
        @pointercancel=${this._onHoldUp}
        @pointerleave=${this._onHoldUp}
      >
        <div class="fill"></div>
        <span class="content"><eg-icon name=${this._barIcon()}></eg-icon>${this._labelText()}</span>
      </button>
    `}_renderSlide(){return u`
      <div
        class="track ${this._statusClass()} ${this._arming?"dragging":""}"
        role="slider"
        aria-label=${this._ariaLabel}
        aria-valuemin="0"
        aria-valuemax="100"
        aria-valuenow=${Math.round(this._vp()*100)}
      >
        <eg-icon class="lock-under" name="lock"></eg-icon>
        <eg-icon class="end" name="lock-open"></eg-icon>
        <div class="fill"></div>
        <span class="label">${this._labelText()}</span>
        <div
          class="knob ${this.disabled?"off":""} ${this.status==="opening"?"loading":""}"
          @pointerdown=${this._onSlideDown}
          @pointermove=${this._onSlideMove}
          @pointerup=${this._onSlideUp}
          @pointercancel=${this._onSlideUp}
        >
          <eg-icon name=${this._knobIcon()}></eg-icon>
        </div>
      </div>
    `}};x.styles=[X,A`
      :host {
        display: block;
      }
      .wrap {
        display: flex;
        flex-direction: column;
        gap: calc(8px * var(--eg-scale, 1));
        align-items: center;
        width: 100%;
      }
      /* ---- общая заливка-прогресс ---- */
      .fill {
        position: absolute;
        inset: 0 auto 0 0;
        width: calc(var(--eg-prog, 0) * 100%);
        background: var(--eg-primary);
        opacity: 0.15;
        transition: width 0.2s ease;
      }
      /* ---- slide: трек 300×80 в масштабе 1 (макет: центрирован, не на всю
         ширину); при --eg-scale трек/ключ растут пропорционально, ширина не
         превышает контейнер (min(...,100%)) — на панели слайдер крупный ---- */
      .track {
        position: relative;
        width: min(calc(300px * var(--eg-scale, 1)), 100%);
        height: calc(80px * var(--eg-scale, 1));
        border-radius: var(--eg-r-full);
        background: var(--eg-elevated);
        overflow: hidden;
        display: flex;
        align-items: center;
        justify-content: center;
        touch-action: none;
        user-select: none;
      }
      /* в покое заливки нет (иначе «залипло»); появляется только при перетаскивании */
      .track .fill {
        width: 0;
      }
      /* при drag правый край заливки строго = центр ключа (не обгоняет) */
      .track.dragging .fill {
        width: calc(
          40px * var(--eg-scale, 1) + var(--eg-prog, 0) * (100% - 80px * var(--eg-scale, 1))
        );
        transition: none;
      }
      /* открытие (loading): доведено до конца — заливка на всю ширину + пульс */
      .track.st-opening .fill {
        width: 100%;
        background: var(--eg-primary);
        opacity: 0.15;
        animation: eg-pulse 1.1s ease-in-out infinite;
      }
      /* закрытый замок под ключом (проявляется при отъезде): иконка 20, центр под ключом */
      .lock-under {
        position: absolute;
        left: calc(30px * var(--eg-scale, 1));
        top: 50%;
        transform: translateY(-50%);
        --eg-icon-size: calc(20px * var(--eg-scale, 1));
        color: var(--eg-text-3);
        z-index: 0;
      }
      /* торец: открытый замок (макет: иконка 20, центр 28px от правого края) */
      .end {
        position: absolute;
        right: calc(18px * var(--eg-scale, 1));
        top: 50%;
        transform: translateY(-50%);
        --eg-icon-size: calc(20px * var(--eg-scale, 1));
        color: var(--eg-text-3);
        z-index: 0;
      }
      .track .label {
        position: relative;
        z-index: 1;
        font-size: calc(17px * var(--eg-scale, 1));
        font-weight: 600;
        color: var(--eg-text);
      }
      .knob {
        position: absolute;
        top: calc(6px * var(--eg-scale, 1));
        left: calc(6px * var(--eg-scale, 1) + var(--eg-prog, 0) * (100% - 80px * var(--eg-scale, 1)));
        width: calc(68px * var(--eg-scale, 1));
        height: calc(68px * var(--eg-scale, 1));
        border-radius: 50%;
        background: var(--eg-primary);
        color: var(--eg-on-fill);
        display: flex;
        align-items: center;
        justify-content: center;
        cursor: grab;
        touch-action: none;
        z-index: 2;
        --eg-icon-size: calc(28px * var(--eg-scale, 1));
        transition: left 0.18s ease;
      }
      .track.dragging .knob {
        transition: none;
        cursor: grabbing;
      }
      .knob.off {
        opacity: 0.5;
      }
      /* slide success: зелёный трек + «Открыто» + ключ справа */
      .track.st-opened .fill {
        background: var(--eg-success);
        opacity: 1;
        width: 100%;
      }
      .track.st-opened .label {
        color: var(--eg-on-fill);
      }
      .track.st-opened .knob {
        background: var(--eg-success);
      }
      /* success: ключ-knob уехал вправо и накрыл торец — торец прячем */
      .track.st-opened .end {
        display: none;
      }
      /* ---- hold/tap: outlined-пилюля, контент неподвижен, заливка бежит ---- */
      .pill {
        position: relative;
        width: 100%;
        min-height: calc(64px * var(--eg-scale, 1));
        border-radius: var(--eg-r-full);
        border: 2px solid var(--eg-primary);
        background: transparent;
        color: var(--eg-text);
        display: flex;
        align-items: center;
        justify-content: center;
        overflow: hidden;
        cursor: pointer;
        touch-action: none;
        user-select: none;
        font: inherit;
        padding: 0 calc(16px * var(--eg-scale, 1));
      }
      .pill.arming .fill {
        transition: none;
      }
      .pill .fill {
        opacity: 0.2;
      }
      .pill .content {
        position: relative;
        z-index: 1;
        display: inline-flex;
        align-items: center;
        gap: calc(8px * var(--eg-scale, 1));
        font-size: calc(17px * var(--eg-scale, 1));
        font-weight: 600;
        --eg-icon-size: calc(24px * var(--eg-scale, 1));
      }
      .pill[disabled] {
        opacity: 0.5;
        cursor: not-allowed;
      }
      .pill.st-opened {
        border-color: var(--eg-success);
      }
      .pill.st-opened .fill {
        background: var(--eg-success);
        opacity: 1;
        width: 100%;
      }
      .pill.st-opened .content {
        color: var(--eg-on-fill);
      }
      /* ---- подпись под контролом ---- */
      .caption {
        font-size: calc(12px * var(--eg-scale, 1));
        color: var(--eg-text-3);
        text-align: center;
      }
      .caption.st-opened {
        color: var(--eg-success);
      }
      .caption.st-error {
        color: var(--eg-error);
      }
      /* спиннер на ключе слайдера / иконке пилюли во время открытия */
      .knob.loading eg-icon,
      .pill.st-opening .content eg-icon {
        animation: eg-spin 0.8s linear infinite;
      }
      @keyframes eg-spin {
        to {
          transform: rotate(360deg);
        }
      }
      @keyframes eg-pulse {
        0%,
        100% {
          opacity: 0.12;
        }
        50% {
          opacity: 0.26;
        }
      }
      @media (prefers-reduced-motion: reduce) {
        .fill,
        .knob {
          transition: none;
        }
        .knob.loading eg-icon,
        .pill.st-opening .content eg-icon,
        .track.st-opening .fill {
          animation: none;
        }
      }
    `],c([v()],x.prototype,"mode",2),c([v({type:Boolean})],x.prototype,"disabled",2),c([v()],x.prototype,"label",2),c([v()],x.prototype,"uiLang",2),c([v()],x.prototype,"status",2),c([g()],x.prototype,"_progress",2),c([g()],x.prototype,"_arming",2),x=c([R("eg-open-control")],x);function I(e){if(e===3)return!0;let t=e&&typeof e=="object"&&"error"in e?e.error:void 0;return!!t&&typeof t=="object"&&t.code===3}function ne(e){if(e instanceof Error)return e.message;if(typeof e=="string")return e;if(typeof e=="number")return I(e)?"Connection lost":`ошибка соединения ${e}`;if(e&&typeof e=="object"){let t=e;if(typeof t.message=="string")return t.message;if(t.error&&typeof t.error.message=="string")return t.error.message}return"неизвестная ошибка"}function _i(e){if(I(e))return"connection_lost";let t=e&&typeof e=="object"&&"code"in e?e.code:void 0;return typeof t=="string"&&/^[a-z0-9_]{1,40}$/i.test(t)?t:"error"}function fi(e,t,i=!1){return!t||e==="denied"?!1:e==="granted"||i}function vi(e,t,i){return e?t==="denied"?"denied":t==="prompt"&&!i?"prompt":"none":"no_https"}function V(e){try{e.node&&(e.node.port.onmessage=null,e.node.disconnect()),e.src?.disconnect()}catch{}try{e.stream?.getTracks().forEach(t=>t.stop())}catch{}try{e.ac?.close().catch(()=>{})}catch{}e.node=void 0,e.src=void 0,e.stream=void 0,e.ac=void 0}var Xe=class oe{constructor(t,i=()=>{}){this._getConn=t,this._onChange=i,this.active=!1,this.lastError="",this._sent=0,this._captureAnnounced=!1}hasGrantedBefore(){try{return typeof localStorage<"u"&&localStorage.getItem(oe._GRANT_KEY)==="1"}catch{return!1}}markGranted(){try{typeof localStorage<"u"&&localStorage.setItem(oe._GRANT_KEY,"1")}catch{}}async queryPermission(){try{return(await navigator.permissions?.query({name:"microphone"}))?.state??"unknown"}catch{return"unknown"}}get secure(){return typeof window<"u"&&window.isSecureContext===!0}stats(){let t=this._getConn();return{active:this.active,engaged:this.engaged,handler:this._sub!==void 0,sub:t!==void 0&&this._sub!==void 0&&this._sub.socket===t.socket,sent:this._sent}}get engaged(){return this.active||this._starting!==void 0}start(){if(this.active)return Promise.resolve();if(this._starting)return this._starting;let t={};this._run=t,this._sent=0,this._emit("ul_start");let i=this._start(t).finally(()=>{this._starting===i&&(this._starting=void 0,this._onChange())});return this._starting=i,this._onChange(),i}async _start(t){let i=this._getConn();if(!i){this._fail("нет связи с Home Assistant");return}if(!navigator.mediaDevices?.getUserMedia){this._fail("микрофон недоступен (нужен HTTPS-origin)");return}let s={};this._startRes=s;let r=()=>this._run===t?!1:(V(s),!0);try{let a=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:!0,noiseSuppression:!0,autoGainControl:!0}});if(s.stream=a,r())return;this._capture(!0);let n=window.AudioContext||window.webkitAudioContext,o=new n;s.ac=o;let l=o.sampleRate;if(await this._subscribing?.catch(()=>{}),r())return;if(!this._validSub(i,l))try{await this._subscribe(i,l)}catch(h){if(!I(h))throw h;this._emit("ul_lost")}if(r()||(await o.audioWorklet.addModule(this._workletUrl()),r()))return;let m=new AudioWorkletNode(o,"eg-pcm-int16",{numberOfOutputs:0});s.node=m,m.port.onmessage=h=>{this._sendFrame(h.data,l,m)};let p=o.createMediaStreamSource(a);s.src=p,p.connect(m),this._startRes===s&&(this._startRes=void 0),this._ctx={ac:o,stream:a,node:m,src:p},this._emit("ul_on"),this.active=!0,this.lastError="",this.markGranted(),this._onChange()}catch(a){if(r())return;this._capture(!1),V(s),this._fail(ne(a))}}stop(){this.engaged&&this._emit("ul_stop"),this._capture(!1),this._run=void 0,this._starting=void 0,this._startRes&&V(this._startRes),this._startRes=void 0;let t=this._ctx;if(this._ctx=void 0,t&&V(t),this.active=!1,this._wUrl){try{URL.revokeObjectURL(this._wUrl)}catch{}this._wUrl=void 0}this._onChange()}_validSub(t,i){let s=this._sub;if(!(!s||!t.socket||s.socket!==t.socket||s.sampleRate!==i))return s}_subscribe(t,i){let s=(async()=>{try{let r={handlerId:(await t.sendMessagePromise({type:"elektronny_gorod/intercom_uplink",sample_rate:i})).handler_id,sampleRate:i,socket:t.socket};return this._sub=r,this._emit("ul_sub"),r}finally{this._subscribing=void 0}})();return this._subscribing=s,s}_sendFrame(t,i,s){let r=this._getConn(),a=r?.socket;if(!r||!a||a.readyState!==1)return;let n=this._validSub(r,i);if(!n){this._subscribing||(this._emit("ul_resub"),this._subscribe(r,i).catch(l=>{I(l)?this._emit("ul_lost"):this._ctx?.node===s&&this._fail(ne(l))}));return}let o=new Uint8Array(1+t.byteLength);o[0]=n.handlerId,o.set(new Uint8Array(t.buffer),1),a.send(o),this._sent++}_emit(t){try{this.onEvent?.(t)}catch{}}_capture(t){if(this._captureAnnounced!==t){this._captureAnnounced=t;try{this.onCapture?.(t)}catch{}}}_fail(t){this._emit("ul_err"),this.lastError=t,this.stop()}_workletUrl(){if(this._wUrl)return this._wUrl;let t=`
      class EgPcmInt16 extends AudioWorkletProcessor {
        process(inputs) {
          const ch = inputs[0] && inputs[0][0];
          if (ch && ch.length) {
            const i16 = new Int16Array(ch.length);
            for (let i = 0; i < ch.length; i++) {
              const s = Math.max(-1, Math.min(1, ch[i]));
              i16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
            }
            this.port.postMessage(i16, [i16.buffer]);
          }
          return true;
        }
      }
      registerProcessor("eg-pcm-int16", EgPcmInt16);`;return this._wUrl=URL.createObjectURL(new Blob([t],{type:"application/javascript"})),this._wUrl}};Xe._GRANT_KEY="eg-intercom-mic-granted";var mi=Xe,bi=8e3;function yi(e){let t=~e&255,i=t>>4&7,s=(((t&15)<<3)+132<<i)-132;return t&128?0-s:s}var wi=(()=>{let e=new Float32Array(256);for(let t=0;t<256;t++)e[t]=yi(t)/32768;return e})();function xi(e){let t=new Float32Array(e.length);for(let i=0;i<e.length;i++)t[i]=wi[e[i]];return t}function Ei(e){let t=atob(e),i=new Uint8Array(t.length);for(let s=0;s<t.length;s++)i[s]=t.charCodeAt(s);return i}function $i(e,t,i){if(t===i||e.length===0)return e;let s=Math.max(1,Math.round(e.length*i/t)),r=new Float32Array(s),a=t/i;for(let n=0;n<s;n++){let o=n*a,l=Math.floor(o),m=o-l,p=e[Math.min(l,e.length-1)],h=e[Math.min(l+1,e.length-1)];r[n]=p+(h-p)*m}return r}var ki={target:.08,max:.25,min:.01},Ai=class{constructor(e=ki){this._opts=e,this._next=0}schedule(e,t){let i=this._next-e;if(i<this._opts.min)this._next=e+this._opts.target;else if(i>this._opts.max)return null;let s=this._next;return this._next+=t,s}reset(){this._next=0}rebase(e,t){this._next=t+Math.max(0,this._next-e)}floor(e){e>this._next&&(this._next=e)}lead(e){return Math.max(0,this._next-e)}},Ci=160;function Si(e,t){return e!=="auto"?e:/Android/i.test(t)?"call":"media"}var Oe="playback";function Pe(e){return typeof e=="number"&&Number.isFinite(e)?Math.round(e*1e3):void 0}function Di(){try{let e=(typeof navigator>"u"?void 0:navigator)?.audioSession?.type;return typeof e=="string"?e:void 0}catch{return}}var Mi=class{constructor(e,t=()=>{}){this._getConn=e,this._onChange=t,this.active=!1,this.lastError="",this._rx=0,this._played=0,this._dropped=0,this._muted=!1,this._route="media",this._routeCfg="media",this._captureOpen=!1,this._sched=new Ai,this._nativeRate=!0,this._onReady=()=>{let i=this._run,s=this._getConn();if(!i||!this.active||!s?.socket||this._sub?.socket===s.socket||this._resubscribing)return;this._sub=void 0,this._sched.reset(),this._emit("dl_resub");let r=this._subscribe(s,i).then(()=>this._emit("dl_sub")).catch(a=>{this._lostOrFail(i,a)}).finally(()=>{this._resubscribing===r&&(this._resubscribing=void 0)});this._resubscribing=r}}get engaged(){return this.active||this._starting!==void 0}get blocked(){return this.engaged&&this._output()?.ac.state!=="running"}get route(){return this._route}get muted(){return this._muted}stats(){let e=this._output(),t=e?.ac,i=(this._last??e)?.ac;return{sub:this._sub!==void 0,active:this.active,muted:this._muted,ctx:t?.state??"none",buf_ms:i?Math.round(this._sched.lead(i.currentTime)*1e3):0,rx:this._rx,played:this._played,dropped:this._dropped,route:this._route,route_cfg:this._routeCfg,ctx_src:e?.src??"none",after_capture:e?.afterCapture??!1,latency_hint:e?.hint,ctx_rate:t?.sampleRate,base_ms:Pe(t?.baseLatency),out_ms:Pe(t?.outputLatency),as_type:Di()}}setMuted(e){this._muted=e;for(let t of[this._own,this._call])t&&(t.gain.gain.value=e?0:1)}setRoute(e,t=e){this._route=e,this._routeCfg=t,this._syncCall()}setCapture(e){this._captureOpen!==e&&(this._captureOpen=e,this._syncCall(),this._onChange())}prime(){let e=this._ensureContext();e&&e.state!=="running"&&e.resume().then(this._onChange,()=>{this._emit("ctx_resume_err"),this._onChange()})}start(){if(this.active)return Promise.resolve();if(this._starting)return this._starting;let e={};this._run=e;let t=this._start(e).finally(()=>{this._starting===t&&(this._starting=void 0),this._syncCall(),this._onChange()});return this._starting=t,this._syncCall(),t}stop(){this._run=void 0,this._starting=void 0,this._resubscribing=void 0,this.active=!1,this._dropSub(),this._detachReady(),this._silence(),this._syncCall();let e=this._own?.ac;e&&e.state==="running"&&e.suspend().catch(()=>{}),this._onChange()}dispose(){this.stop();let e=this._own?.ac;this._own=void 0,e&&(e.removeEventListener("statechange",this._onChange),e.close().catch(()=>{}))}async _start(e){this._rx=0,this._played=0,this._dropped=0;let t=this._getConn();if(!t){this._fail(e,"нет связи с Home Assistant");return}this.prime(),this._attachReady(t);let i=!1;try{await this._subscribe(t,e)}catch(s){if(!this._lostOrFail(e,s))return;i=!0}this._run===e&&(i||this._emit("dl_sub"),this.active=!0,this.lastError="",i&&t.socket&&this._onReady())}_lostOrFail(e,t){return this._emit(`dl_err_${_i(t)}`),I(t)?!0:(this._fail(e,ne(t)),!1)}async _subscribe(e,t){let i=await e.subscribeMessage(r=>this._onEvent(r,t),{type:"elektronny_gorod/intercom_downlink"},{resubscribe:!1}),s=e.socket;if(this._run!==t||!s){i().catch(()=>{});return}this._sub={unsub:i,socket:s}}_onEvent(e,t){if(this._run===t){if("ended"in e){this._emit("dl_ended"),this.stop();return}e.codec!=="PCMU"||typeof e.data!="string"||this._play(xi(Ei(e.data)),e.sample_rate??bi)}}_play(e,t){let i=this._output(),s=Math.round(e.length/Ci);if(this._rx+=s,!i||i.ac.state!=="running"||e.length===0){this._dropped+=s;return}i!==this._last&&this._moveTo(i);let r=i.ac,a=e.length/t,n=this._sched.schedule(r.currentTime,a);if(n===null){this._dropped+=s;return}this._played+=s,i.end=Math.max(i.end,n+a);let o=r.createBufferSource();o.buffer=this._buffer(r,e,t),o.connect(i.gain),o.onended=()=>{i.sources.delete(o),o.disconnect()},i.sources.add(o),o.start(n)}_output(){return this._call&&this._call.ac.state==="running"?this._call:this._own}_syncCall(){let e=this._route==="call"&&this._captureOpen&&this.engaged;e&&!this._call?this._openCall():!e&&this._call&&this._closeCall()}_openCall(){let e=window.AudioContext||window.webkitAudioContext;if(!e)return;let t=new e({latencyHint:Oe});t.addEventListener("statechange",()=>this._emit(`call_ctx_${t.state}`)),this._call=this._makeOutput(t,"call",Oe,!0)}_closeCall(){let e=this._call;e&&(this._call=void 0,this._silenceOutput(e),e.ac.close().catch(()=>{}),this._last===e&&(this._last=void 0,this._sched.reset(),this._emit("dl_out_own")))}_moveTo(e){let t=this._last;this._last=e,t&&(t.ac.state==="running"?this._sched.rebase(t.ac.currentTime,e.ac.currentTime):this._sched.reset(),this._emit(`dl_out_${e.src}`)),this._sched.floor(e.end)}_makeOutput(e,t,i,s){let r=e.createGain();return r.gain.value=this._muted?0:1,r.connect(e.destination),{ac:e,gain:r,src:t,hint:i,afterCapture:s,sources:new Set,end:0}}_buffer(e,t,i){if(this._nativeRate)try{let a=e.createBuffer(1,t.length,i);return a.getChannelData(0).set(t),a}catch{this._nativeRate=!1}let s=$i(t,i,e.sampleRate),r=e.createBuffer(1,s.length,e.sampleRate);return r.getChannelData(0).set(s),r}_ensureContext(){if(this._own)return this._own.ac;let e=window.AudioContext||window.webkitAudioContext;if(!e)return;let t=new e;return this._own=this._makeOutput(t,"own","interactive",this._captureOpen),t.addEventListener("statechange",this._onChange),t.addEventListener("statechange",()=>this._emit(`ctx_${t.state}`)),t}_attachReady(e){this._readyConn!==e&&(this._detachReady(),e.addEventListener?.("ready",this._onReady),this._readyConn=e)}_detachReady(){this._readyConn?.removeEventListener?.("ready",this._onReady),this._readyConn=void 0}_dropSub(){let e=this._sub;this._sub=void 0,e&&this._getConn()?.socket===e.socket&&e.unsub().catch(()=>{})}_silence(){for(let e of[this._own,this._call])e&&this._silenceOutput(e);this._last=void 0,this._sched.reset()}_silenceOutput(e){for(let t of e.sources)try{t.onended=null,t.stop(),t.disconnect()}catch{}e.sources.clear(),e.end=0}_emit(e){try{this.onEvent?.(e)}catch{}}_fail(e,t){this._run===e&&(this.lastError=t,this.stop())}},Ti="custom_components.elektronny_gorod.card",Bi="eg-card diag ",Oi={intervalMs:2e3,minGapMs:500},Pi=20;function Ri(e){let t=/Android/i.test(e)?"android":/iPhone|iPad|iPod/i.test(e)?"ios":/Macintosh|Mac OS X/i.test(e)?"mac":/Windows/i.test(e)?"windows":/Linux|X11/i.test(e)?"linux":"other",i=/Edg\//.test(e)?`edge${q(e,/Edg\/(\d+)/)}`:/Firefox\//.test(e)?`firefox${q(e,/Firefox\/(\d+)/)}`:/Chrome\//.test(e)?`chrome${q(e,/Chrome\/(\d+)/)}`:/Safari\//.test(e)||/AppleWebKit/.test(e)?`safari${q(e,/Version\/(\d+)/)}`:"other",s=[t,i];return(/; wv\)/.test(e)||/iPhone|iPad/.test(e)&&!/Safari\//.test(e))&&s.push("webview"),/Home ?Assistant/i.test(e)&&s.push("ha-app"),s.join("/")}function q(e,t){return t.exec(e)?.[1]??""}function Fi(e){let t=new Map,i=[];for(let n of e)i.push(n),typeof n.id=="string"&&t.set(n.id,n);let s=i.find(n=>n.type==="transport"&&typeof n.selectedCandidatePairId=="string"),r=(s&&t.get(s.selectedCandidatePairId))??i.find(n=>n.type==="candidate-pair"&&(n.selected===!0||n.nominated===!0&&n.state==="succeeded")),a={};if(r){let n=t.get(r.localCandidateId),o=t.get(r.remoteCandidateId);a.pair={state:r.state,local:Re(n),remote:Re(o),rtt_ms:typeof r.currentRoundTripTime=="number"?Math.round(r.currentRoundTripTime*1e3):void 0}}for(let n of i){if(n.type!=="inbound-rtp")continue;let o=n.kind??n.mediaType;o==="video"?a.in_video=Fe(n,["bytesReceived","packetsReceived","packetsLost","framesReceived","framesDecoded","framesDropped","keyFramesDecoded","pliCount","nackCount","freezeCount"]):o==="audio"&&(a.in_audio=Fe(n,["bytesReceived","packetsReceived","packetsLost"]))}return a}function Re(e){if(!e)return;let t=typeof e.candidateType=="string"?e.candidateType:"?",i=typeof e.protocol=="string"?e.protocol:"?",s=typeof e.relayProtocol=="string"?`/${e.relayProtocol}`:"";return`${t}/${i}${s}`}function Fe(e,t){let i={};for(let s of t)typeof e[s]=="number"&&(i[s]=e[s]);return i}var Li=/(^|_)(address|ip|port|url|token|candidate|place|account|call_?id|entity)/i,zi=/\b(?:\d{1,3}\.){3}\d{1,3}\b/,Ui=/\b[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7}\b/i;function ue(e){if(Array.isArray(e))return e.map(ue);if(e&&typeof e=="object"){let t={};for(let[i,s]of Object.entries(e))Li.test(i)||s===void 0||(t[i]=ue(s));return t}return typeof e=="string"&&(zi.test(e)||Ui.test(e)||/:\/\//.test(e))?"[scrubbed]":e}function Je(e,t){let i=[...e.querySelectorAll(t)];for(let s of e.querySelectorAll("*"))s.shadowRoot&&i.push(...Je(s.shadowRoot,t));return i}var Qe=[["ha-web-rtc-player","webrtc"],["ha-hls-player","hls"],["webrtc-camera","webrtc-camera"]];function Hi(e){return Qe.filter(([t])=>Je(e,t).length>0).map(([,t])=>t)}function et(e){let t=e.getRootNode().host?.localName??"?";return Qe.find(([i])=>i===t)?.[1]??t}function Ii(e){let t=typeof e.getVideoPlaybackQuality=="function"?e.getVideoPlaybackQuality():void 0;return{by:et(e),paused:e.paused,muted:e.muted,rs:e.readyState,ct:Math.round((e.currentTime||0)*10)/10,frames:t?.totalVideoFrames,dropped:t?.droppedVideoFrames,w:e.videoWidth||void 0,h:e.videoHeight||void 0}}var le="__egCallPeerConnections";function Ni(e=window){let t=e,i=t.RTCPeerConnection;if(t[le]||typeof i!="function"||typeof WeakRef!="function")return;let s=new Set,r=class extends i{constructor(...a){super(...a),s.add(new WeakRef(this))}};t.RTCPeerConnection=r,t[le]=s}function ji(e,t=window){let i=t[le],s=e.srcObject;if(!i||!s||typeof s.getTracks!="function")return;let r=new Set(s.getTracks());for(let a of i){let n=a.deref();if(!n||n.connectionState==="closed"){i.delete(a);continue}if(n.getReceivers().some(o=>r.has(o.track)))return n}}var Vi=class{constructor(e,t,i=Oi,s=()=>Date.now()){this._collect=e,this._send=t,this._opts=i,this._now=s,this._pending=[],this._lastSent=Number.NEGATIVE_INFINITY,this._seq=0,this._t0=0,this._epoch=0,this._chain=Promise.resolve()}get running(){return this._timer!==void 0}start(e="start"){if(this.running){this.event(e);return}this._t0=this._now(),this._seq=0,this._lastSent=Number.NEGATIVE_INFINITY,this._timer=setInterval(()=>this._tick(),this._opts.intervalMs),this.event(e)}event(e){if(!this.running)return;this._pending[this._pending.length-1]!==e&&this._pending.length<Pi&&this._pending.push(e);let t=this._lastSent+this._opts.minGapMs-this._now();t<=0?this._flush():this._flushTimer||(this._flushTimer=setTimeout(()=>{this._flushTimer=void 0,this._flush()},t))}stop(e="stop"){this.running&&(clearInterval(this._timer),this._timer=void 0,this._flushTimer&&clearTimeout(this._flushTimer),this._flushTimer=void 0,this._pending.push(e),this._flush())}cancel(){this._timer&&clearInterval(this._timer),this._timer=void 0,this._flushTimer&&clearTimeout(this._flushTimer),this._flushTimer=void 0,this._pending=[],this._epoch++}_tick(){this._now()-this._lastSent<this._opts.minGapMs||this._flush()}_flush(){this._flushTimer&&clearTimeout(this._flushTimer),this._flushTimer=void 0;let e=this._pending;this._pending=[],this._lastSent=this._now();let t=++this._seq,i=(this._lastSent-this._t0)/1e3,s=this._epoch;this._chain=this._chain.then(()=>this._emit(e,t,i,s))}async _emit(e,t,i,s){if(s!==this._epoch)return;let r;try{r=await this._collect()}catch{r={collect_error:!0}}if(s!==this._epoch)return;let a=ue({seq:t,t:Math.round(i*10)/10,ev:e,...r});try{await this._send(Bi+JSON.stringify(a))}catch{}}},qi=new Set(["slide","hold","tap"]);function Wi(e,t){return e&&qi.has(e)?e:t?"slide":"hold"}function Gi(){return typeof window<"u"&&typeof window.matchMedia=="function"&&window.matchMedia("(pointer: coarse)").matches}var Ki="elektronny_gorod";function Le(e){if(!e||typeof e!="object")return"";let t=e.message;return typeof t=="string"?t.trim():""}function ze(e){if(!e||typeof e!="object")return"";let t=e;if(t.translation_domain!==Ki)return"";let i=t.translation_key;return typeof i=="string"?i.trim():""}function Zi(e,t){return!e||!t||!Object.prototype.hasOwnProperty.call(t,e)?"":t[e]??""}function Yi(e,t){if(!e)return"";let i=typeof t=="string"||typeof t=="number"?String(t):"";return`${e}|${i}`}function Xi(e,t,i){if(typeof e=="string")return e.trim()||t;let s=e&&typeof e=="object"?e.error:void 0;return Zi(ze(e)||ze(s),i)||Le(e)||Le(s)||t}function Ji(e,t,i){return t==="answer"&&(e==="ringing"||e==="error")?"connecting":i&&e==="connecting"?"error":e}var Qi=A`
  /* ---- баннер ошибки действия (answer/hangup) ---- */
  .service-error {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: calc(10px * var(--eg-scale, 1));
    padding: calc(10px * var(--eg-scale, 1)) calc(12px * var(--eg-scale, 1));
    border-radius: var(--eg-r-md);
    background: var(--eg-error-bg);
    color: var(--eg-error);
    font-size: calc(13px * var(--eg-scale, 1));
    font-weight: 500;
    line-height: 1.35;
    text-align: left;
  }
  .se-text {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .se-close {
    flex: none;
    width: calc(28px * var(--eg-scale, 1));
    height: calc(28px * var(--eg-scale, 1));
    border: none;
    border-radius: var(--eg-r-full);
    background: transparent;
    color: var(--eg-error);
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    padding: 0;
  }
  .se-close eg-icon {
    --eg-icon-size: calc(16px * var(--eg-scale, 1));
  }
  /* ---- idle-заглушка (узел aSs3Z) ---- */
  ha-card.idle {
    height: 100%;
    box-sizing: border-box;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 18px;
  }
  .idle-box {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: calc(18px * var(--eg-scale, 1));
    text-align: center;
  }
  .idle-ico {
    width: calc(76px * var(--eg-scale, 1));
    height: calc(76px * var(--eg-scale, 1));
    border-radius: var(--eg-r-full);
    background: var(--eg-elevated);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .idle-ico eg-icon {
    --eg-icon-size: calc(36px * var(--eg-scale, 1));
    color: var(--eg-text-3);
  }
  .idle-title {
    font-size: calc(22px * var(--eg-scale, 1));
    font-weight: 700;
    color: var(--eg-text);
  }
  .idle-sub {
    font-size: calc(15px * var(--eg-scale, 1));
    color: var(--eg-text-2);
    max-width: 40ch;
  }
  .idle-chips {
    display: flex;
    flex-wrap: wrap;
    gap: calc(10px * var(--eg-scale, 1));
    justify-content: center;
    padding-top: calc(6px * var(--eg-scale, 1));
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: calc(7px * var(--eg-scale, 1));
    padding: calc(9px * var(--eg-scale, 1)) calc(16px * var(--eg-scale, 1));
    border-radius: var(--eg-r-full);
    background: var(--eg-elevated);
    color: var(--eg-text-2);
    font-size: calc(14px * var(--eg-scale, 1));
    font-weight: 500;
  }
  .chip eg-icon {
    --eg-icon-size: calc(16px * var(--eg-scale, 1));
    color: var(--eg-text-2);
  }
  ha-card.idle .service-error {
    width: 100%;
    box-sizing: border-box;
    max-width: 44ch;
  }
  /* ---- компактная строка (layout: compact) — узел aSs3Z ---- */
  ha-card.compact {
    height: auto;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
    padding: 12px;
    box-sizing: border-box;
  }
  ha-card.compact .service-error {
    flex-basis: 100%;
  }
  .cx-thumb {
    position: relative;
    width: 80px;
    height: 60px;
    flex: none;
    border-radius: 10px;
    overflow: hidden;
    background: #20262b;
  }
  .cx-thumb eg-call-video {
    position: absolute;
    inset: 0;
  }
  .cx-live {
    position: absolute;
    top: 6px;
    left: 6px;
    padding: 2px 6px;
    border-radius: var(--eg-r-full);
    background: rgba(211, 47, 47, 0.88);
    color: #fff;
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 0.04em;
  }
  .cx-info {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .cx-name {
    font-size: 15px;
    font-weight: 700;
    color: var(--eg-text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .cx-status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    font-weight: 500;
    color: var(--badge, var(--eg-text-2));
  }
  .cx-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--badge, var(--eg-text-2));
    flex: none;
  }
  .cx-btns {
    display: flex;
    gap: 8px;
    flex: none;
  }
  .q-btn {
    width: 44px;
    height: 44px;
    border-radius: 50%;
    border: none;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--eg-elevated);
    color: var(--eg-text);
  }
  .q-btn eg-icon {
    --eg-icon-size: 20px;
  }
  .q-btn.q-open {
    background: var(--eg-primary);
    color: var(--eg-on-fill);
  }
  .q-btn.q-accept {
    background: var(--eg-success);
    color: var(--eg-on-fill);
  }
  .q-btn.q-reject {
    background: var(--eg-error);
    color: var(--eg-on-fill);
  }
  .q-btn[disabled] {
    cursor: not-allowed;
    opacity: 0.5;
  }
`,es=["auto","media","call"],ts=500,is=["pause","playing","waiting","stalled","error","emptied"],ee=new Set(["ringing","connecting","active","error"]),ss=6e3,rs=3e3,Ue=3e4,as=2500,f=class extends E{constructor(){super(),this._config={},this._muted=!1,this._audioBlocked=!1,this._compactVideoLive=!1,this._micActive=!1,this._micPerm="unknown",this._openStatus="idle",this._now=Date.now(),this._ringingSince=0,this._errDismissed=new Set,this._endedEntity="",this._endedDuration="",this._pendingAction=null,this._answerFailed=!1,this._serviceError="",this._doorbells=[],this._openAction="hold",this._prevKey="",this._prevCallId="",this._detached=!1,this._activeGen=0,this._actionGen=0,this._prevPhases=new Map,this._mic=new mi(()=>this.hass?.connection,()=>{this._micActive=this._mic.engaged,this.requestUpdate()}),this._diag=new Vi(()=>this._collectDiag(),e=>this.hass?.callService("system_log","write",{message:e,level:"info",logger:Ti})),this._diagVideos=new WeakSet,this._downlink=new Mi(()=>this.hass?.connection,()=>{this._audioBlocked=this._downlink.blocked,this.requestUpdate()}),this._clearEnded=()=>{let e=!!this._endedEntity&&this._phase==="ended";this._cancelEndedTimer(),e&&this._clearServiceError(),this.requestUpdate()},this._unmute=()=>{this._downlink.prime(),this._muted=!1,this._downlink.setMuted(!1)},this._dismissServiceError=()=>{this._serviceError=""},this._clearServiceError=()=>{this._serviceError="",this._answerFailed=!1},this._answer=()=>{this._pendingAction===null&&(this._clearServiceError(),this._config.layout!=="compact"&&this._downlink.prime(),this._diagStart("answer_tap"),this._runCallService("answer",_(this._lang).serviceError.answerFailed))},this._hangup=()=>{this._pendingAction!=="hangup"&&(this._clearServiceError(),this._diagEvent("hangup_tap"),this._runCallService("hangup",_(this._lang).serviceError.hangupFailed))},this._toggleMute=()=>{this._downlink.prime(),this._muted=!this._muted,this._downlink.setMuted(this._muted)},this._toggleMic=async()=>{this._mic.engaged?this._mic.stop():await this._mic.start(),this._micPerm=await this._mic.queryPermission()},this._open=async()=>{let e=this._active?.lock;if(!(!e||!this.hass)){this._dismissServiceError(),this._openStatus="opening";try{await this.hass.callService("lock","unlock",{entity_id:e}),this._openStatus="opened"}catch{this._openStatus="error"}this._openReset&&clearTimeout(this._openReset),this._openReset=window.setTimeout(()=>{this._openStatus="idle",this.requestUpdate()},rs)}},this._dismiss=()=>{this._dismissServiceError(),this.dispatchEvent(new CustomEvent("eg-dismiss",{bubbles:!0,composed:!0}))},this._retry=()=>{this._answer()},this._onCompactVideoLive=e=>{this._compactVideoLive=e.detail.live,this._onDiagVideoLive(e)},this._onDiagWsReady=()=>this._diagEvent("ws_ready"),this._onDiagWsDisconnected=()=>this._diagEvent("ws_disconnected"),this._onDiagVisibility=()=>this._diagEvent(`vis_${document.visibilityState}`),this._onDiagPageHide=()=>this._diagStop("pagehide"),this._onDiagVideoLive=e=>{this._diagEvent(e.detail.live?"video_live":"video_stall")},this._onDiagVideo=e=>{this._diagEvent(e.detail.name)},this._mic.onCapture=e=>this._downlink.setCapture(e)}setConfig(e){let t=e?.doorbells??(e?.call_state?[{call_state:e.call_state,doorbell_camera:e.doorbell_camera,lock:e.lock,name:e.name,address:e.address}]:[]);if(!t.length||t.some(s=>!s.call_state))throw new Error("eg-intercom-call-card: укажите 'doorbells' (с call_state) или 'call_state'");let i=e.guest_audio_route??"auto";if(!es.includes(i))throw new Error("eg-intercom-call-card: guest_audio_route — 'auto', 'media' или 'call'");this._config=e,this._doorbells=t,this._downlink.setRoute(Si(i,typeof navigator>"u"?"":navigator.userAgent),i),e.diagnostics===!1?this._diagStop("",!1):typeof window<"u"&&Ni(),this._openAction=Wi(e.open_action,Gi())}getCardSize(){return 8}static getStubConfig(){return{camera:"",doorbells:[{call_state:"",doorbell_camera:"",lock:""}]}}connectedCallback(){super.connectedCallback(),this._detached&&(this._detached=!1,this._endedEntity&&this._clearEnded(),this._prevKey="",this._prevCallId="",this._syncPhase(!0))}disconnectedCallback(){super.disconnectedCallback(),this._detached=!0,this._activeGen++,this._prevCallId="",this._resetActionState(),this._diagStop("card_removed"),this._mic.stop(),this._downlink.dispose(),this._stopTick(),this._errHide&&clearTimeout(this._errHide),this._openReset&&clearTimeout(this._openReset),this._cancelEndedTimer()}_phaseOf(e){let t=this.hass?.states[e.call_state]?.state;return Jt(t)}get _active(){let e=this._doorbells.find(t=>ee.has(this._phaseOf(t))&&!this._errDismissed.has(t.call_state));if(e)return e;if(this._endedEntity)return this._doorbells.find(t=>t.call_state===this._endedEntity)}get _phase(){let e=this._active;if(!e)return"idle";let t=this._phaseOf(e);return ee.has(t)?t:e.call_state===this._endedEntity?"ended":"idle"}get _intercomName(){let e=this._active;if(e?.name)return e.name;let t=(e?this.hass?.states[e.call_state]?.attributes:void 0)?.intercom_name;return(typeof t=="string"?t.replace(/\s+/g," ").trim():"")||this._config.name||_(this._lang).nameFallback}get _address(){return this._active?.address??this._config.address??""}get _lang(){return Ge(this.hass)}get _startedAtMs(){let e=this._active,t=e?this.hass?.states[e.call_state]?.attributes?.started_at:void 0;if(typeof t!="string")return;let i=Date.parse(t);return Number.isNaN(i)?void 0:i}willUpdate(e){if(e.has("hass")){for(let t of this._doorbells){let i=this._phaseOf(t),s=this._prevPhases.get(t.call_state);this._prevPhases.set(t.call_state,i),this._errDismissed.has(t.call_state)&&i!=="error"&&this._errDismissed.delete(t.call_state),i==="ended"&&s!==void 0&&ee.has(s)&&s!=="error"&&!this._detached&&this._enterEnded(t)}this._detached||this._syncPhase(!1)}}_activeCallIdentity(e=this._active){return e?Yi(e.call_state,this.hass?.states[e.call_state]?.attributes?.call_id):""}_syncPhase(e){let t=this._active,i=this._phase;this._endedEntity&&i!=="ended"&&this._cancelEndedTimer();let s=this._activeCallIdentity(t),r=t?`${s}|${i}`:"idle";if(r!==this._prevKey){let a=s!==this._prevCallId;this._prevKey=r,this._prevCallId=s,a&&this._resetActionState(),this._onPhase(i,t,e)}}_enterEnded(e){this._endedDuration=this._durationOf(e),this._endedEntity=e.call_state,this._endedHide&&clearTimeout(this._endedHide),this._endedHide=window.setTimeout(()=>this._clearEnded(),as)}_cancelEndedTimer(){this._endedHide&&(clearTimeout(this._endedHide),this._endedHide=void 0),this._endedEntity=""}_durationOf(e){let t=this.hass?.states[e.call_state]?.attributes?.started_at;if(typeof t!="string")return"";let i=Date.parse(t);return Number.isNaN(i)?"":this._mmss(Math.max(0,Math.floor((Date.now()-i)/1e3)))}_onPhase(e,t,i=!1){e==="active"?this._diagStart("phase_active"):e==="connecting"?this._diagEvent("phase_connecting"):e!=="ringing"&&this._diagStop(`phase_${e}`),e==="active"?this._enterActive(i):e==="ringing"?(this._ringingSince=Date.now(),this._startTick()):this._exitActive(),e==="error"&&t&&this._scheduleErrDismiss(t.call_state),(e==="idle"||e==="ringing")&&(this._openStatus="idle"),this._syncErrorOnPhase(e)}_syncErrorOnPhase(e){e!=="connecting"&&(this._answerFailed=!1),e==="idle"||e==="ringing"?this._resetActionState():e==="active"&&(this._serviceError="")}async _enterActive(e=!1){let t=++this._activeGen,i=()=>t===this._activeGen&&this.isConnected&&this._phase==="active";if(e||(this._muted=!1),this._config.layout!=="compact"&&(this._downlink.setMuted(this._muted),this._downlink.start()),this._startTick(),!(this._config.mic===!1||(this._micPerm=await this._mic.queryPermission(),!i()))&&this._config.mic_autostart!==!1&&fi(this._micPerm,this._mic.secure,this._mic.hasGrantedBefore())){if(await this._mic.start(),!i())return;this._micPerm=await this._mic.queryPermission()}}_exitActive(){this._activeGen++,this._mic.stop(),this._downlink.stop(),this._stopTick(),this._audioBlocked=!1}_startTick(){this._stopTick(),this._now=Date.now(),this._tick=window.setInterval(()=>{this._now=Date.now()},1e3)}_stopTick(){this._tick&&(clearInterval(this._tick),this._tick=void 0)}_scheduleErrDismiss(e){this._errHide&&clearTimeout(this._errHide),this._errHide=window.setTimeout(()=>{this._errDismissed=new Set(this._errDismissed).add(e),this.requestUpdate()},ss)}_resetActionState(){this._actionGen++,this._pendingAction=null,this._answerFailed=!1,this._serviceError=""}async _runCallService(e,t){let i=this.hass;if(!i)return;let s=++this._actionGen,r=this._activeCallIdentity();this._pendingAction=e;try{await i.callService("elektronny_gorod",e)}catch(a){if(s!==this._actionGen||!this.isConnected||this._activeCallIdentity()!==r)return;let n=Xi(a,t,_(this._lang).serviceError.reasons);this._onCallServiceError(e,n)}finally{s===this._actionGen&&(this._pendingAction=null)}}_onCallServiceError(e,t){this._serviceError=t,e==="answer"&&this._phase==="connecting"&&(this._answerFailed=!0),this._diagEvent(`${e}_error`),e==="answer"&&this._phase!=="active"&&this._phase!=="connecting"&&this._diagStop("answer_error")}_timerText(){let e=this._startedAtMs;if(e===void 0)return"";let t=Math.max(0,Math.floor((this._now-e)/1e3));return this._mmss(t)}_mmss(e){let t=String(Math.floor(e/60)).padStart(2,"0"),i=String(e%60).padStart(2,"0");return`${t}:${i}`}_answerWindow(){if(!this._ringingSince)return{text:"",fraction:0};let e=Math.max(0,Ue-(this._now-this._ringingSince)),t=Math.ceil(e/1e3);return{text:`${Math.floor(t/60)}:${String(t%60).padStart(2,"0")}`,fraction:e/Ue}}_stageState(e,t,i){return li({ended:i==="ended",isError:e.isError,callCamera:t!==void 0&&t===this._config.camera,answered:i==="active",cam:t?this.hass?.states[t]:void 0})}get _micBanner(){return this._config.mic===!1||this._phase!=="active"||this._micActive?"none":vi(this._mic.secure,this._micPerm,this._mic.hasGrantedBefore())}get _micBlocked(){return!this._mic.secure||this._micPerm==="denied"}render(){let e=this._active;if(!e)return this._renderIdle();let t=Ji(this._phase,this._pendingAction,this._answerFailed),i=Qt(t),s=ei(i.video,{camera:this._config.camera,doorbell_camera:e.doorbell_camera});if(this._config.layout==="compact")return this._renderCompact(e,t,i,s);let r=this._stageState(i,s,t);return u`
      <ha-card class="phase-${t}">
        <div class="content">
          ${this._renderHeader()}
          ${this._renderStatus(i,t)}
          <div class="stage">
            <eg-call-stage
              .hass=${this.hass}
              .uiLang=${this._lang}
              .entity=${s}
              .live=${r==="live"}
              .soundOff=${t==="active"&&this._muted&&!this._audioBlocked}
              .stageState=${r}
              .audioBlocked=${this._audioBlocked}
              @unmute=${this._unmute}
              @video-live=${this._onDiagVideoLive}
              @video-diag=${this._onDiagVideo}
            ></eg-call-stage>
          </div>
          <div class="controls">
            ${(()=>{let a=this._micBanner;return a!=="none"?this._renderMicBanner(a):d})()}
            <div class="open-area">
              ${i.showOpen?this._renderOpen():d}
            </div>
            ${this._renderActions(i)}
          </div>
        </div>
      </ha-card>
    `}_renderHeader(){let e=this._address;return u`
      <header>
        <div class="hgroup">
          <span class="name" title=${this._intercomName}>${this._intercomName}</span>
          ${e?u`<span class="addr">${e}</span>`:d}
        </div>
        <button class="close" @click=${this._dismiss} aria-label=${_(this._lang).minimize}>
          <eg-icon name="x"></eg-icon>
        </button>
      </header>
    `}_renderStatus(e,t){let i=e.showTimer&&this._config.timer!=="off",s=e.showAnswerWindow?this._answerWindow():null;return u`
      <div class="statusrow">
        <div class="strow">
          <span class="badge" style="--badge:${Te(t)}">
            <span class="dot" aria-hidden="true"></span>
            <span>${_(this._lang).status[t]??""}</span>
          </span>
          ${s?u`<span class="countdown"><eg-icon name="timer"></eg-icon>${s.text}</span>`:i?u`<span class="timer">${this._timerText()}</span>`:t==="ended"&&this._endedDuration?u`<span class="timer ended-dur">${this._endedDuration}</span>`:d}
        </div>
        ${s?u`<div class="window"><div class="fill" style="width:${s.fraction*100}%"></div></div>`:d}
        ${this._renderServiceError()}
      </div>
    `}_renderServiceError(){return this._serviceError?u`
      <div class="service-error" role="alert">
        <span class="se-text">${this._serviceError}</span>
        <button
          class="se-close"
          type="button"
          @click=${this._dismissServiceError}
          aria-label=${_(this._lang).serviceError.dismiss}
        >
          <eg-icon name="x"></eg-icon>
        </button>
      </div>
    `:d}_doorbellNames(){return this._doorbells.map(e=>{let t=this.hass?.states[e.call_state]?.attributes?.intercom_name;return e.name??(typeof t=="string"?t:"")}).filter(Boolean)}_renderIdle(){let e=this._doorbellNames();return u`
      <ha-card class="idle">
        <div class="idle-box" role="status">
          <div class="idle-ico"><eg-icon name="door-closed"></eg-icon></div>
          <div class="idle-title">${this._config.idle_text??_(this._lang).idle.title}</div>
          <div class="idle-sub">${_(this._lang).idle.sub}</div>
          ${e.length?u`<div class="idle-chips">
                ${e.map(t=>u`<span class="chip"><eg-icon name="door-open"></eg-icon>${t}</span>`)}
              </div>`:d}
          ${this._renderServiceError()}
        </div>
      </ha-card>
    `}_renderCompact(e,t,i,s){let r=this._stageState(i,s,t);return u`
      <ha-card class="compact phase-${t}">
        <div class="cx-thumb">
          ${ci(r)?u`<eg-call-video
                .hass=${this.hass}
                .entity=${s}
                @video-live=${this._onCompactVideoLive}
                @video-diag=${this._onDiagVideo}
              ></eg-call-video>`:d}
          ${r==="live"&&this._compactVideoLive?u`<span class="cx-live">LIVE</span>`:d}
        </div>
        <div class="cx-info">
          <span class="cx-name" title=${this._intercomName}>${this._intercomName}</span>
          <span class="cx-status" style="--badge:${Te(t)}">
            <span class="cx-dot" aria-hidden="true"></span>
            <span>${this._compactStatus(t)}</span>
          </span>
        </div>
        <div class="cx-btns">
          ${i.showOpen&&e.lock?this._quickBtn("key-round",_(this._lang).open.slide,this._open,"q-open"):d}
          ${i.actions.map(a=>this._quickAction(a))}
        </div>
        ${this._renderServiceError()}
      </ha-card>
    `}get _diagEnabled(){return this._config.diagnostics!==!1}_diagStart(e){if(this._diagEnabled){if(!this._diag.running){this._downlink.onEvent=i=>this._diagEvent(i),this._mic.onEvent=i=>this._diagEvent(i);let t=this.hass?.connection;t?.addEventListener?.("ready",this._onDiagWsReady),t?.addEventListener?.("disconnected",this._onDiagWsDisconnected),this._diagConn=t,document.addEventListener("visibilitychange",this._onDiagVisibility),window.addEventListener("pagehide",this._onDiagPageHide)}this._diag.start(e)}}_diagEvent(e){this._diagEnabled&&this._diag.event(e)}_diagStop(e,t=!0){if(!t)this._diag.cancel();else if(this._diag.running)this._diag.stop(e);else return;this._downlink.onEvent=void 0,this._mic.onEvent=void 0,this._diagConn?.removeEventListener?.("ready",this._onDiagWsReady),this._diagConn?.removeEventListener?.("disconnected",this._onDiagWsDisconnected),this._diagConn=void 0,document.removeEventListener("visibilitychange",this._onDiagVisibility),window.removeEventListener("pagehide",this._onDiagPageHide)}async _collectDiag(){let e=this.shadowRoot,t=e?me(e):[];for(let s of t){if(this._diagVideos.has(s))continue;this._diagVideos.add(s);let r=et(s);for(let a of is)s.addEventListener(a,()=>this._diagEvent(`v_${a}_${r}`))}let i;for(let s of t){let r=ji(s);if(r){i={conn:r.connectionState,ice:r.iceConnectionState};try{let a=await Promise.race([r.getStats(),new Promise(n=>setTimeout(()=>n(void 0),ts))]);a&&Object.assign(i,Fi(a.values()))}catch{i.stats_error=!0}break}}return{ph:this._phase,vis:document.visibilityState,ua:Ri(navigator.userAgent??""),stream:e?Hi(e):[],video:t.map(Ii),rtc:i,dl:this._downlink.stats(),ul:this._mic.stats()}}_quickAction(e){let t=_(this._lang).action,i=this._pendingAction==="hangup";switch(e){case"accept":return this._quickBtn("phone",t.accept,this._answer,"q-accept",i);case"reject":case"cancel":case"hangup":return this._quickBtn("phone-off",t.hangup,this._hangup,"q-reject",i);case"close":return this._quickBtn("x",t.close,this._clearEnded,"");default:return d}}_quickBtn(e,t,i,s,r=!1){return u`
      <button class="q-btn ${s}" @click=${i} aria-label=${t} ?disabled=${r}>
        <eg-icon name=${e}></eg-icon>
      </button>
    `}_compactStatus(e){let t=_(this._lang).compact;return e==="ringing"?`${t.call} · ${this._answerWindow().text}`:e==="active"?`${t.talk} · ${this._timerText()}`:e==="connecting"?t.connecting:e==="ended"?this._endedDuration?`${t.ended} · ${this._endedDuration}`:t.ended:e==="error"?t.error:""}_renderMicBanner(e){let t=_(this._lang).micBanner[e];return u`
      <div class="mic-banner" role="alert">
        <eg-icon name="mic-off"></eg-icon>
        <div class="mb-text">
          <span class="mb-title">${t.title}</span>
          <span class="mb-sub">${t.sub}</span>
        </div>
        ${t.cta?u`<button class="mb-btn" @click=${this._toggleMic}>${t.cta}</button>`:d}
      </div>
    `}_renderOpen(){return u`
      <eg-open-control
        .mode=${this._openAction}
        .status=${this._openStatus}
        .uiLang=${this._lang}
        ?disabled=${!this._active?.lock}
        @open=${this._open}
      ></eg-open-control>
    `}_circle(e,t,i,s="",r=!1){return u`
      <button class="circle ${s}" @click=${i} aria-label=${t} ?disabled=${r}>
        <span class="ic"><eg-icon name=${e}></eg-icon></span>
        <small>${t}</small>
      </button>
    `}_renderActions(e){return u`<div class="actions">${e.actions.map(t=>this._renderAction(t))}</div>`}_renderAction(e){let t=_(this._lang).action,i=this._pendingAction==="hangup";switch(e){case"accept":return this._circle("phone",t.accept,this._answer,"accept",i);case"reject":return this._circle("phone-off",t.reject,this._hangup,"reject",i);case"cancel":return this._circle("phone-off",t.cancel,this._hangup,"reject",i);case"connecting":return this._spinnerBtn(t.connecting);case"mic":return this._config.mic===!1?d:this._renderMic();case"sound":return this._audioBlocked?this._circle("volume-x",t.soundOff,this._unmute,"warn"):this._circle(this._muted?"volume-x":"volume-2",t.sound,this._toggleMute);case"hangup":return this._circle("phone-off",t.hangup,this._hangup,"reject",i);case"retry":return this._circle("refresh-cw",t.retry,this._retry,"retry",i);case"close":return this._circle("x",t.close,this._clearEnded);default:return d}}_spinnerBtn(e){return u`
      <div class="circle spinner-btn" role="status" aria-label=${e} aria-busy="true">
        <span class="ic"><eg-icon class="spin" name="loader-circle"></eg-icon></span>
        <small>${e}</small>
      </div>
    `}_renderMic(){let e=_(this._lang).action;if(this._micBlocked)return this._circle("mic-off",e.micNoAccess,this._toggleMic,"mic-blocked");let t=this._micActive?"mic":"mic-off",i=this._micActive?e.micOff:e.micOn;return u`<button class="circle" @click=${this._toggleMic} aria-label=${i}>
      <span class="ic"><eg-icon name=${t}></eg-icon></span><small>${e.mic}</small>
    </button>`}};f.styles=[X,Qi,A`
      :host {
        display: block;
        height: 100%;
        /* адаптив по собственной ширине карточки (телефон / планшет / десктоп / панель) */
        container-type: inline-size;
      }
      ha-card {
        height: 100%;
        box-sizing: border-box;
        background: var(--eg-card);
        border-radius: var(--eg-r-card);
      }
      .content {
        display: flex;
        flex-direction: column;
        gap: 20px;
        /* заполняем высоту карточки; вертикальный экран → верт. отступы вдвое больше
           горизонтальных (16), с учётом safe-area панели/телефона */
        min-height: 100%;
        padding: max(32px, env(safe-area-inset-top)) 16px max(32px, env(safe-area-inset-bottom));
        box-sizing: border-box;
      }
      /* Адаптивный масштаб контента: телефон = 1, на большом экране крупнее
         (настенная панель/десктоп — «читаемо с ~1м», UX §10). Наследуется в
         дочерние компоненты (open-control) через --eg-scale. */
      .content,
      ha-card.idle {
        --eg-scale: 1;
      }
      @container (min-width: 700px) {
        .content,
        ha-card.idle {
          --eg-scale: 1.35;
        }
      }
      @container (min-width: 1100px) {
        .content,
        ha-card.idle {
          --eg-scale: 1.7;
        }
      }
      @container (min-width: 1600px) {
        .content,
        ha-card.idle {
          --eg-scale: 2;
        }
      }
      /* шапка/статус/видео — сверху, фиксированной высоты */
      header,
      .statusrow,
      .stage {
        flex: none;
      }
      /* зона контролов заполняет остаток: слайдер по центру, кнопки — по нижней кромке */
      .controls {
        flex: 1;
        display: flex;
        flex-direction: column;
        gap: 20px;
      }
      .controls .open-area {
        flex: 1;
        align-items: center;
      }
      .controls .actions {
        margin-top: auto;
      }
      /* ---- широкий контейнер (планшет / настенная панель / десктоп): 2 колонки.
         Порог 760px: видео + контролы РЯДОМ вертикально компактнее вертикального
         стека, поэтому на невысоких экранах ничего не переполняется (у стека
         video 16:9 + баннер + слайдер + кнопки не влезают по высоте). */
      @container (min-width: 760px) {
        .content {
          display: grid;
          /* Узкая колонка контролов фикс. ширины → видео (1fr) получает
             максимум ширины, а значит и высоты (оно всегда 16:9). Кнопки/
             слайдер — базового размера (.controls сбрасывает --eg-scale в 1):
             на десктопе (мышь, близко) укрупнённые touch-таргеты не нужны. */
          grid-template-columns: 1fr 320px;
          grid-template-areas:
            "header header"
            "status status"
            "stage controls";
          column-gap: 28px;
          row-gap: 20px;
          align-items: start;
          /* grid default align-content = stretch → строки растягивались (дыры);
             start = контент сверху, строка stage/controls по высоте видео */
          align-content: start;
          padding: 24px;
        }
        header {
          grid-area: header;
        }
        .statusrow {
          grid-area: status;
        }
        .stage {
          grid-area: stage;
          align-self: start;
        }
        /* Колонка контролов = высоте видео (align-self: stretch). Flex-поток
           (из базового .controls): баннер сверху, слайдер по центру свободного
           места, кнопки по нижней кромке — без наложения при любой высоте видео
           (в т.ч. на узком 760–900, где видео невысокое). */
        .controls {
          grid-area: controls;
          align-self: stretch;
          /* Базовый размер контролов на широком экране: --eg-scale укрупняет
             текст/оверлеи для читаемости, но кнопки/слайдер от него раздувались
             до ~2× («как для слепых» на десктопе). Здесь сбрасываем в 1. */
          --eg-scale: 1;
        }
      }
      /* ≥900px: видео уже выше стека контролов → абсолютное позиционирование,
         слайдер строго по ЦЕНТРУ видео, кнопки по нижней кромке, баннер сверху.
         На 760–900 остаётся flex-поток (выше) — иначе слайдер/кнопки налезали
         бы друг на друга на невысоком видео. */
      @container (min-width: 900px) {
        .controls {
          position: relative;
          display: block;
        }
        .controls .mic-banner {
          position: absolute;
          top: 0;
          left: 0;
          right: 0;
        }
        .controls .open-area {
          position: absolute;
          top: 50%;
          left: 0;
          right: 0;
          transform: translateY(-50%);
        }
        .controls .actions {
          position: absolute;
          bottom: 0;
          left: 0;
          right: 0;
        }
      }
      /* ---- шапка: имя + адрес + свернуть ---- */
      header {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 12px;
      }
      .hgroup {
        display: flex;
        flex-direction: column;
        gap: 3px;
        min-width: 0;
      }
      .name {
        font-size: calc(22px * var(--eg-scale, 1));
        font-weight: 700;
        line-height: 1.15;
        color: var(--eg-text);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .addr {
        font-size: calc(13px * var(--eg-scale, 1));
        color: var(--eg-text-2);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .close {
        flex: none;
        width: calc(44px * var(--eg-scale, 1));
        height: calc(44px * var(--eg-scale, 1));
        border: none;
        border-radius: var(--eg-r-full);
        background: var(--eg-elevated);
        color: var(--eg-text-2);
        display: flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
      }
      .close eg-icon {
        --eg-icon-size: calc(20px * var(--eg-scale, 1));
      }
      /* ---- статус-строка: бейдж + таймер/countdown + окно ответа ---- */
      .statusrow {
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      .strow {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
      }
      .badge {
        display: inline-flex;
        align-items: center;
        gap: calc(7px * var(--eg-scale, 1));
        padding: calc(5px * var(--eg-scale, 1)) calc(12px * var(--eg-scale, 1));
        border-radius: var(--eg-r-full);
        font-size: calc(13px * var(--eg-scale, 1));
        font-weight: 600;
        color: var(--badge, var(--eg-text-2));
        background: color-mix(in srgb, var(--badge, var(--eg-text-2)) 18%, transparent);
      }
      .badge .dot {
        width: calc(8px * var(--eg-scale, 1));
        height: calc(8px * var(--eg-scale, 1));
        border-radius: 50%;
        background: var(--badge, var(--eg-text-2));
      }
      .countdown {
        display: inline-flex;
        align-items: center;
        gap: calc(6px * var(--eg-scale, 1));
        font-size: calc(15px * var(--eg-scale, 1));
        color: var(--eg-text-2);
      }
      .countdown eg-icon {
        --eg-icon-size: calc(15px * var(--eg-scale, 1));
      }
      .timer {
        font-family: var(--eg-mono);
        font-size: calc(17px * var(--eg-scale, 1));
        font-weight: 600;
        color: var(--eg-text);
        font-variant-numeric: tabular-nums;
      }
      .timer.ended-dur {
        color: var(--eg-text-3);
        font-weight: 500;
      }
      .window {
        width: 100%;
        height: 4px;
        border-radius: var(--eg-r-full);
        background: var(--eg-elevated);
        overflow: hidden;
      }
      .window .fill {
        height: 100%;
        border-radius: var(--eg-r-full);
        background: var(--eg-warning);
        transition: width 1s linear;
      }
      /* ---- баннер «нет доступа к микрофону» ---- */
      .mic-banner {
        display: flex;
        align-items: center;
        gap: calc(12px * var(--eg-scale, 1));
        padding: calc(12px * var(--eg-scale, 1));
        border-radius: var(--eg-r-md);
        background: var(--eg-warning-bg);
      }
      .mic-banner > eg-icon {
        --eg-icon-size: calc(20px * var(--eg-scale, 1));
        color: var(--eg-warning);
      }
      .mb-text {
        display: flex;
        flex-direction: column;
        gap: 2px;
        flex: 1;
        min-width: 0;
      }
      .mb-title {
        font-size: calc(13px * var(--eg-scale, 1));
        font-weight: 600;
        color: var(--eg-warning);
      }
      .mb-sub {
        font-size: calc(12px * var(--eg-scale, 1));
        color: var(--eg-text-2);
      }
      .mb-btn {
        flex: none;
        border: 1px solid var(--eg-warning);
        background: transparent;
        color: var(--eg-warning);
        font: inherit;
        font-size: calc(13px * var(--eg-scale, 1));
        font-weight: 600;
        border-radius: var(--eg-r-full);
        padding: calc(6px * var(--eg-scale, 1)) calc(14px * var(--eg-scale, 1));
        cursor: pointer;
      }
      /* ---- видео-стейдж ---- */
      .stage {
        position: relative;
        width: 100%;
        aspect-ratio: 16 / 9;
        border-radius: var(--eg-r-md);
        overflow: hidden;
        background: var(--eg-elevated);
      }
      @keyframes spin {
        to {
          transform: rotate(360deg);
        }
      }
      @media (prefers-reduced-motion: reduce) {
        .spin {
          animation: none;
        }
      }
      /* ---- зона «Открыть» ---- */
      .open-area {
        display: flex;
        justify-content: center;
      }
      .open-area eg-open-control {
        width: 100%;
      }
      /* ---- ряд действий: круги top-align (как в макете), gap 28 ---- */
      .actions {
        display: flex;
        gap: calc(28px * var(--eg-scale, 1));
        justify-content: center;
        align-items: flex-start;
        flex-wrap: wrap;
      }
      .circle {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: calc(8px * var(--eg-scale, 1));
        border: none;
        background: none;
        cursor: pointer;
        color: var(--eg-text);
        font: inherit;
        padding: 0;
      }
      .circle .ic {
        width: calc(68px * var(--eg-scale, 1));
        height: calc(68px * var(--eg-scale, 1));
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        background: var(--eg-elevated);
        color: var(--eg-text);
      }
      .circle .ic eg-icon {
        --eg-icon-size: calc(28px * var(--eg-scale, 1));
      }
      .circle small {
        font-size: calc(12px * var(--eg-scale, 1));
        font-weight: 500;
        color: var(--eg-text-2);
      }
      .circle[disabled] {
        cursor: not-allowed;
        opacity: 0.5;
      }
      /* Все кнопки ряда — единый стиль: круг 68, иконка 28, подпись fs12/fw500/text-2.
         Акцент действия — только ЦВЕТОМ круга (см. call-card-ux-production.md §6/§9). */
      .circle.accept .ic {
        background: var(--eg-success);
        color: var(--eg-on-fill);
      }
      .circle.reject .ic {
        background: var(--eg-error);
        color: var(--eg-on-fill);
      }
      .circle.retry .ic {
        background: var(--eg-primary);
        color: var(--eg-on-fill);
      }
      /* audio_blocked: «Звук выкл.» — warning-иконка на elevated */
      .circle.warn .ic {
        color: var(--eg-warning);
      }
      .circle.warn small {
        color: var(--eg-warning);
      }
      /* микрофон недоступен: красный индикатор «Нет доступа» (iUNo1) */
      .circle.mic-blocked .ic {
        background: var(--eg-error-bg);
        color: var(--eg-error);
      }
      .circle.mic-blocked small {
        color: var(--eg-error);
      }
      /* «Соединяем…» — неинтерактивно, приглушённый крутящийся loader */
      .spinner-btn {
        cursor: default;
      }
      .spinner-btn small {
        color: var(--eg-text-3);
      }
      .spinner-btn .ic eg-icon.spin {
        color: var(--eg-text-2);
        animation: spin 0.9s linear infinite;
      }
    `],c([v({attribute:!1})],f.prototype,"hass",2),c([g()],f.prototype,"_config",2),c([g()],f.prototype,"_muted",2),c([g()],f.prototype,"_audioBlocked",2),c([g()],f.prototype,"_compactVideoLive",2),c([g()],f.prototype,"_micActive",2),c([g()],f.prototype,"_micPerm",2),c([g()],f.prototype,"_openStatus",2),c([g()],f.prototype,"_now",2),c([g()],f.prototype,"_ringingSince",2),c([g()],f.prototype,"_errDismissed",2),c([g()],f.prototype,"_endedEntity",2),c([g()],f.prototype,"_endedDuration",2),c([g()],f.prototype,"_pendingAction",2),c([g()],f.prototype,"_answerFailed",2),c([g()],f.prototype,"_serviceError",2),f=c([R("eg-intercom-call-card")],f);window.customCards=window.customCards||[];window.customCards.push({type:"eg-intercom-call-card",name:"EG Intercom — Call screen / ЭГ Домофон — Экран вызова",description:"Doorbell incoming call & talk: video+audio, open door, accept/hang up, mic — one card for all intercoms. Входящий вызов и разговор с домофоном: видео+звук, открыть дверь, принять/завершить, микрофон.",preview:!1});export{f as EgIntercomCallCard,Xi as extractServiceError};
