import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function AIAssistant() {
  return (
    <PlaceholderPage
      title="AI Assistant"
      description="Interactive Retrieval-Augmented Generation (RAG) and agent-powered project Q&A."
      plannedCapabilities={[
        'Natural-language querying across issues, PRs, commits, and docs',
        'Grounded answers backed by ChromaDB vector retrieval and Neo4j graph context',
        'Multi-step reasoning via LangChain / LangGraph agents',
      ]}
    />
  );
}
