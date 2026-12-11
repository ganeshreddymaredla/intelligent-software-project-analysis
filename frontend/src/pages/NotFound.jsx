import { FileQuestion } from 'lucide-react';
import { Link } from 'react-router-dom';
import Button from '../components/Button.jsx';
import Card from '../components/Card.jsx';
import EmptyState from '../components/EmptyState.jsx';
import PageHeader from '../components/PageHeader.jsx';
import { useDocumentTitle } from '../hooks/useDocumentTitle.js';

export default function NotFound() {
  useDocumentTitle('Page Not Found');

  return (
    <div className="mx-auto w-full max-w-4xl space-y-6 p-4 sm:p-6">
      <PageHeader
        title="Page Not Found"
        description="The requested route does not exist in the current application foundation."
        badge="404"
      />

      <Card>
        <EmptyState
          icon={FileQuestion}
          title="Route not found"
          description="Use the navigation sidebar or return to the Dashboard to continue exploring the platform."
          action={
            <Link to="/">
              <Button variant="primary">Return to Dashboard</Button>
            </Link>
          }
        />
      </Card>
    </div>
  );
}
