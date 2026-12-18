package com.blitz.app.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import com.blitz.app.ui.theme.BlitzTheme
import org.junit.Rule
import org.junit.Test

/** Instrumentation test; requires an emulator/device to execute. */
class BrandHeaderTest {
    @get:Rule
    val composeRule = createComposeRule()

    @Test
    fun brandHeaderIsDisplayed() {
        composeRule.setContent { BlitzTheme { BrandHeader() } }
        composeRule.onNodeWithText("BLITZ").assertIsDisplayed()
    }
}
