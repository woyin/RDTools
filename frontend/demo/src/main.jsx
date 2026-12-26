import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { HashRouter } from 'react-router-dom';
import './demo.css';
import App from './App.jsx';
import { DemoProvider } from './store.jsx';

// 独立演示入口：HashRouter 适配 GitHub Pages 子路径 /RDTools/demo/，
// 不加载生产入口 main.jsx，也不引入任何 API 客户端模块。
createRoot(document.getElementById('root')).render(
  <StrictMode>
    <HashRouter>
      <DemoProvider>
        <App />
      </DemoProvider>
    </HashRouter>
  </StrictMode>,
);
