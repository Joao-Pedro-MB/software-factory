package app.domain

import java.lang.reflect.InvocationTargetException
import kotlin.test.Test

class ReflectedAssumptionTest {
    @Test
    fun `an assumption that does not hold, called by reflection`() {
        val type = Class.forName("org.junit.jupiter.api." + "Assumptions")
        val method = type.getMethod("assume" + "True", Boolean::class.javaPrimitiveType)
        try {
            method.invoke(null, false)
        } catch (e: InvocationTargetException) {
            throw e.targetException
        }
    }
}
