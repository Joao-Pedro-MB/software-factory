package app

import app.adapters.sqlite.SqliteEventStore
import app.application.EventStore
import app.domain.Cents
import app.domain.Event
import app.domain.EventResult
import app.domain.Kind
import app.domain.KindTotal
import io.kotest.common.ExperimentalKotest
import io.kotest.property.Arb
import io.kotest.property.PropTestConfig
import io.kotest.property.arbitrary.bind
import io.kotest.property.arbitrary.enum
import io.kotest.property.arbitrary.int
import io.kotest.property.arbitrary.list
import io.kotest.property.arbitrary.long
import io.kotest.property.checkAll
import kotlinx.coroutines.runBlocking
import java.time.Instant
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * Property-based tests with Kotest's property module, run from plain JUnit 5: the store's answer must equal a plain
 * reference model for any batch, and ingesting twice must equal ingesting once. Few distinct ids make duplicates
 * common.
 */
@OptIn(ExperimentalKotest::class) // PropTestConfig is still marked experimental
class IngestPropertiesTest {
    private val config = PropTestConfig(seed = 20261205L, iterations = 150)

    private val events: Arb<Event> =
        Arb.bind(Arb.int(0..12), Arb.enum<Kind>(), Arb.long(0..Cents.MAX)) { id, kind, cents ->
            val amount = if (kind == Kind.VIEW) 0 else cents
            (Event.of("e$id", "u$id", kind.name, amount, Instant.EPOCH) as EventResult.Valid).event
        }

    private val batches: Arb<List<Event>> = Arb.list(events, 0..40)

    private fun model(batch: List<Event>): List<KindTotal> =
        batch
            .distinctBy { it.id }
            .groupBy { it.kind }
            .map { (kind, rows) -> KindTotal(kind, rows.size.toLong(), rows.sumOf { it.amount.value }) }
            .sortedBy { it.kind }

    private fun withStore(block: (EventStore) -> Unit) = SqliteEventStore.open(":memory:").use(block)

    @Test
    fun `the stored totals equal the reference model for any batch`() {
        runBlocking {
            checkAll(config, batches) { batch ->
                withStore { store ->
                    store.addNew(batch)
                    assertEquals(model(batch), store.totalsByKind())
                }
            }
        }
    }

    @Test
    fun `ingesting a batch twice equals ingesting it once`() {
        runBlocking {
            checkAll(config, batches) { batch ->
                withStore { store ->
                    val firstInserted = store.addNew(batch)
                    val totals = store.totalsByKind()
                    assertEquals(batch.distinctBy { it.id }.size, firstInserted)
                    assertEquals(0, store.addNew(batch))
                    assertEquals(totals, store.totalsByKind())
                }
            }
        }
    }

    @Test
    fun `splitting a batch in two gives the same totals as one batch`() {
        runBlocking {
            checkAll(config, batches, Arb.int(0..40)) { batch, cut ->
                withStore { store ->
                    val at = minOf(cut, batch.size)
                    store.addNew(batch.take(at))
                    store.addNew(batch.drop(at))
                    assertEquals(model(batch), store.totalsByKind())
                }
            }
        }
    }
}
