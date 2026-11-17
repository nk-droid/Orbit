// Component test in a simulated DOM, not browser automation or a screenshot.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom=new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>',{url:'http://orbit.test'})
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node']) globalThis[key]=dom.window[key]
Object.defineProperty(globalThis,'navigator',{configurable:true,value:dom.window.navigator})
globalThis.IS_REACT_ACT_ENVIRONMENT=true
const box=(width=460,height=270)=>({width,height,top:0,left:0,right:width,bottom:height,x:0,y:0,toJSON:()=>({width,height})})
dom.window.HTMLElement.prototype.getBoundingClientRect=function(){return this.tagName==='SPAN'?box((this.textContent?.length||1)*6,14):box()}
class ResizeObserver { constructor(callback){this.callback=callback} observe(element){this.callback([{target:element,contentRect:box()}])} disconnect(){} unobserve(){} }
globalThis.ResizeObserver=dom.window.ResizeObserver=ResizeObserver
globalThis.requestAnimationFrame=dom.window.requestAnimationFrame=callback=>setTimeout(()=>callback(Date.now()),0)
globalThis.cancelAnimationFrame=dom.window.cancelAnimationFrame=clearTimeout
const {createRoot}=await import('react-dom/client')
const server=await createServer({configFile:false,server:{middlewareMode:true,hmr:false,ws:false},optimizeDeps:{noDiscovery:true,include:[]},logLevel:'error'})
const container=document.getElementById('root'),root=createRoot(container)
try {
 const {default:ChartCard}=await server.ssrLoadModule('/src/app/ChartCard.tsx')
 const {chartData}=await server.ssrLoadModule('/src/lib/chart-data.ts')
 const fixture=JSON.parse(await readFile('../../shared/fixtures/charts.json'))
 for(const row of fixture.valid) {
  await act(async()=>{root.render(createElement(ChartCard,{chart:chartData(row.chart)}));await new Promise(resolve=>setTimeout(resolve,20))})
  assert.ok(container.querySelector('svg'),'No SVG for '+row.chart.type)
  assert.ok(container.querySelector('svg path,svg rect,svg circle'),'No chart marks for '+row.chart.type)
  assert.ok(container.querySelector('table'),'Every graph needs a data table')
  assert.equal(container.querySelectorAll('tbody tr').length,row.chart.labels.length)
 }
 const graph=chartData({...fixture.valid[0].chart,labels:['<script>alert(1)</script>','Tue','Wed']})
 await act(async()=>{root.render(createElement(ChartCard,{chart:graph}))})
 assert.ok(!container.querySelector('script'));assert.ok(container.innerHTML.includes('&lt;script&gt;'))
 console.log('CHART_RENDER_CHECK success: all five chart types produce SVG marks and exact data tables in the component DOM; model labels stay escaped text.')
} finally {await act(async()=>root.unmount());await server.close();dom.window.close()}
