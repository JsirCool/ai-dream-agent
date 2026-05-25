import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { MainLayout } from './layout/MainLayout';
import { Chat } from './pages/Chat';
import { Persona } from './pages/Persona';
import { Config } from './pages/Config';
import { PersonaInsights } from './pages/PersonaInsights';
import { AppProvider } from './store/AppContext';

export default function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<MainLayout />}>
            <Route index element={<Navigate to="/chat" replace />} />
            <Route path="chat" element={<Chat />} />
            <Route path="persona" element={<Persona />} />
            <Route path="persona/insights" element={<PersonaInsights />} />
            <Route path="config" element={<Config />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AppProvider>
  );
}
