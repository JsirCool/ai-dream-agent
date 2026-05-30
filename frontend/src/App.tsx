import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { MainLayout } from './layout/MainLayout';
import { Chat } from './pages/Chat';
import { Persona } from './pages/Persona';
import { Config } from './pages/Config';
import { Dream } from './pages/Dream';
import { Growth } from './pages/Growth';
import { PersonaInsights } from './pages/PersonaInsights';
import { PersonaReview } from './pages/PersonaReview';
import { Evaluation } from './pages/Evaluation';
import { EvaluationResult } from './pages/EvaluationResult';
import { AppProvider } from './store/AppContext';

export default function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<MainLayout />}>
            <Route index element={<Navigate to="/chat" replace />} />
            <Route path="chat" element={<Chat />} />
            <Route path="dream" element={<Dream />} />
            <Route path="growth" element={<Growth />} />
            <Route path="evaluation" element={<Evaluation />} />
            <Route path="evaluation/results/:runId" element={<EvaluationResult />} />
            <Route path="persona" element={<Persona />} />
            <Route path="persona/review/:runId" element={<PersonaReview />} />
            <Route path="persona/insights" element={<PersonaInsights />} />
            <Route path="config" element={<Config />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AppProvider>
  );
}
