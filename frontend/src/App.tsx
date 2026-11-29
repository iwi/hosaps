import { Navigate, Route, Routes } from "react-router";
import Layout from "./components/Layout";
import { usePlayer } from "./lib/player";
import CollectionPage from "./pages/CollectionPage";
import DashboardPage from "./pages/DashboardPage";
import FilmPage from "./pages/FilmPage";
import GameResultsPage from "./pages/GameResultsPage";
import ImportPage from "./pages/ImportPage";
import PersonPage from "./pages/PersonPage";
import PlayPage from "./pages/PlayPage";
import QuestionBankPage from "./pages/QuestionBankPage";
import PlayersPage from "./pages/PlayersPage";
import ReviewMatchesPage from "./pages/ReviewMatchesPage";
import RoomPage from "./pages/RoomPage";
import RoomsPage from "./pages/RoomsPage";
import StatsPage from "./pages/StatsPage";

export default function App() {
  const { playerId } = usePlayer();
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/players" element={<PlayersPage />} />
        {playerId === null ? (
          <Route path="*" element={<Navigate to="/players" replace />} />
        ) : (
          <>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/import" element={<ImportPage />} />
            <Route path="/films" element={<CollectionPage />} />
            <Route path="/films/:filmId" element={<FilmPage />} />
            <Route path="/people/:personId" element={<PersonPage />} />
            <Route path="/play" element={<PlayPage />} />
            <Route path="/play/:gameId" element={<PlayPage />} />
            <Route path="/games/:gameId" element={<GameResultsPage />} />
            <Route path="/rooms" element={<RoomsPage />} />
            <Route path="/rooms/:code" element={<RoomPage />} />
            <Route path="/stats" element={<StatsPage />} />
            <Route path="/stats/:tab" element={<StatsPage />} />
            <Route path="/questions" element={<QuestionBankPage />} />
            <Route path="/review" element={<ReviewMatchesPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </>
        )}
      </Route>
    </Routes>
  );
}
