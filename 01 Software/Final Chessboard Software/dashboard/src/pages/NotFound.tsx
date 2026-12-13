import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { PageContainer } from '@/components/layout/PageContainer'

export default function NotFound() {
  return (
    <PageContainer title="Not found" description="That page does not exist.">
      <Button asChild>
        <Link to="/">Back to the board</Link>
      </Button>
    </PageContainer>
  )
}
